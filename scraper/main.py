"""Hovedprogrammet. Kjøres med:

  python -m scraper.main             alle byene
  python -m scraper.main oslo        bare én by

Hver by (scraper/byer.py) har egne kilder, egne stedsregler (config/byer/<by>.yaml)
og egne datafiler (docs/jobs_<by>.json, data/forst_sett_<by>.json).

Løpet for hver kilde:
  hent lista -> forfilter (tittel, sted, utløpt) -> hent annonsesiden (med cache)
  -> filtrer
Deretter for alle kildene samlet:
  dedup og id -> «først sett» -> sorter -> lagre.

En kilde er en modul i scraper/sources/ med:
  KILDE                       navnet som vises på nettsiden
  hent(klient)                -> list[Annonse] fra listesiden
og valgfritt (hvis lista ikke har alt vi trenger):
  DETALJ_VERSJON              versjonsnummer for cachen
  hent_detaljer(url, klient)  -> dict fra annonsesiden
  berik(annonse, detaljer)    legger detaljene inn i annonsen
  avklar_sted(annonse, klient, cache)  slår opp stedet, bare for annonser som passerte reglene
"""

import json
import os
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from scraper import lagring
from scraper.arbeidsgiver import samme_stilling
from scraper.behandling import dedup, lag_nokkel, sett_forst_sett, sorter
from scraper.byer import BYER
from scraper.datoer import er_utlopt, naa_oslo, vis_frist
from scraper.filtrering import alle_brudd, anvend, forfilter, forklar_sjekk_krav, last_regler, vurder
from scraper.kategori import finn_kategori
from scraper.modell import Annonse
from scraper.nett import Klient
from scraper.sources import epostvarsler


def kjor(kilder=None, naa: datetime | None = None,
         jobs_sti: Path | None = None, logg_sti: Path | None = None,
         cache_sti: Path = lagring.CACHE_STI,
         forst_sett_sti: Path | None = None, by: str = "oslo") -> list[Annonse]:
    """Kjører hele løpet for én by og returnerer annonsene som ble lagret.

    Det som ikke oppgis, hentes fra byens oppsett i scraper/byer.py
    (testene sender inn egne kilder og midlertidige filer).
    """
    b = BYER[by]
    kilder = b.kilder if kilder is None else kilder
    # Oppgir kalleren egne stier (testene), legges de nye filene ved siden av dem,
    # så en test aldri skriver over de ekte filene i docs/ og data/.
    nye_sti = jobs_sti.parent / b.nye_sti.name if jobs_sti else b.nye_sti
    nye_24t_sti = jobs_sti.parent / b.nye_24t_sti.name if jobs_sti else b.nye_24t_sti
    forkastet_sti = logg_sti.parent / b.forkastet_sti.name if logg_sti else b.forkastet_sti
    jobs_sti = jobs_sti or b.jobs_sti
    logg_sti = logg_sti or b.filterlogg_sti
    forst_sett_sti = forst_sett_sti or b.forst_sett_sti
    naa = naa or naa_oslo()

    print(f"\n########## {b.navn} ##########")
    if not kilder:
        # Byen er under arbeid: skriv tomme datafiler, så nettsiden har noe å lese.
        print(f"Ingen kilder for {b.navn} ennå. Skriver tom {jobs_sti.name}.")
        lagring.skriv_jobs([], naa, jobs_sti, {})
        lagring.skriv_nye([], naa, nye_sti)
        lagring.skriv_nye_24t([], naa, nye_24t_sti)
        return []

    regler = last_regler(by=by)
    klient = Klient()
    cache = lagring.Detaljcache(naa, cache_sti)
    med: list[Annonse] = []
    logg: list[dict] = []
    forkastede: list[tuple[Annonse, str]] = []
    totalt_hentet = 0
    feilet: list[str] = []
    kildestatus: dict[str, str] = {}

    hopp_over = _hopp_over()
    beholdes: list[str] = []          # kilder som feilet eller ble hoppet over: forrige annonser beholdes
    epost_forkastet: list[tuple[Annonse, str]] = []
    for kilde in kilder:
        navn = kilde.KILDE
        print(f"\n== {navn} ==")
        if _kildenavn(kilde) in hopp_over:
            # Startet manuelt uten denne kilden (HOPP_OVER), f.eks. når Jobindex har fått sine kjøringer.
            print("  Hoppet over i denne kjøringen (HOPP_OVER). Forrige annonser beholdes.")
            kildestatus[navn] = "hoppet over"
            beholdes.append(navn)
            continue
        try:
            annonser = kilde.hent(klient)
        except Exception as feil:   # én kilde som feiler, skal ikke stoppe de andre
            print(f"  FEIL: {type(feil).__name__}: {feil}")
            feilet.append(navn)
            beholdes.append(navn)
            kildestatus[navn] = "feil"
            continue
        # E-postvarslene kan selv melde «hoppet over» (mangler innlogging), men gir likevel
        # stillingene vi har fra før.
        kildestatus[navn] = getattr(kilde, "status", "ok")
        totalt_hentet += len(annonser)
        print(f"  Hentet fra lista: {len(annonser)}")
        grunner = Counter()
        for a in annonser:
            if hasattr(kilde, "behandle"):         # e-postvarslene har egne regler og eget oppslag
                grunn = kilde.behandle(a, regler, klient, cache, naa)
            else:
                grunn = _vurder_en(a, kilde, regler, klient, cache, naa)
            grunner[_kategori(grunn)] += 1
            logg.append({
                "kilde": navn, "tittel": a.tittel, "url": a.url, "frist": a.frist,
                "status": "med" if grunn is None else "ut",
                "grunn": grunn, "sjekk_krav": a.sjekk_krav_grunner,
            })
            if grunn is None:
                med.append(a)
            elif hasattr(kilde, "behandle"):
                epost_forkastet.append((a, grunn))
            else:
                forkastede.append((a, grunn))
        for g, antall in grunner.most_common():
            print(f"    {g}: {antall}")

    print(f"\nForespørsler totalt: {klient.antall}  "
          f"(annonsesider: {cache.nye} nye, {cache.treff} fra cache)")
    cache.skriv()
    hoppet_over = [n for n in beholdes if kildestatus.get(n) == "hoppet over"]
    if totalt_hentet == 0 and not hoppet_over:
        # Alle kildene feilet eller var tomme – trolig en feil hos oss. Behold forrige jobs.json.
        print(f"Ingen annonser hentet fra noen kilde. {jobs_sti.name} er IKKE endret.")
        lagring.skriv_nye([], naa, nye_sti)      # ingen nye nå, så forrige varsel ikke sendes på nytt
        return med

    # Kilder som feilet eller ble hoppet over: behold annonsene deres fra forrige kjøring (hvis ikke utløpt).
    if beholdes:
        forrige = _forrige_annonser(jobs_sti, beholdes, naa)
        print(f"Beholdt {len(forrige)} annonser fra forrige kjøring for: {', '.join(beholdes)}")
        for a in forrige:
            logg.append({"kilde": a.kilde, "tittel": a.tittel, "url": a.url, "frist": a.frist,
                         "status": "med", "grunn": None, "sjekk_krav": [],
                         "merknad": "Fra forrige kjøring (kilden svarte ikke eller ble hoppet over)"})
        med += forrige

    # Dedup på tvers av kilder, stabil id og «først sett».
    med, duplikater = dedup(med)
    # E-poststillinger som er samme stilling som en NAV- eller Jobindex-annonse i lista
    # (funnet ved oppslaget, selv om titlene er litt ulike), vises bare én gang.
    i_lista = {a.url: a for a in med}
    for a in [a for a in med if a.samme_som and a.samme_som in i_lista and a.samme_som != a.url]:
        med.remove(a)
        duplikater.append((i_lista[a.samme_som], a))
    # Samme e-poststilling kan også ha litt annen tittel enn hos en annen kilde (eller i et annet varsel).
    for a in [a for a in med if a.kilde.endswith("(e-postvarsel)")]:
        lik = next((b for b in med if b is not a
                    and samme_stilling(a.tittel, a.selskap, b.tittel, b.selskap)), None)
        if lik:
            med.remove(a)
            duplikater.append((lik, a))
    logg_per_url = {rad["url"]: rad for rad in logg}
    for beholdt, fjernet in duplikater:
        rad = logg_per_url[fjernet.url]
        rad["status"] = "ut"
        rad["grunn"] = f"Duplikat av {beholdt.kilde}: {beholdt.url}"
        if fjernet.kilde.endswith("(e-postvarsel)"):
            epost_forkastet.append((fjernet, f"Duplikat av {beholdt.kilde}: «{beholdt.tittel}»"))
    print(f"Duplikater slått sammen: {len(duplikater)}")
    for beholdt, fjernet in duplikater:
        print(f"  «{fjernet.tittel}» ({fjernet.kilde}) -> beholdt fra {beholdt.kilde}")

    historikk = sett_forst_sett(med, lagring.les_forst_sett(forst_sett_sti), naa)
    lagring.skriv_forst_sett(historikk, forst_sett_sti)

    # Lesbare «Sjekk krav»-grunner til nettsiden (etter dedup, så alle versjonenes grunner er med).
    for a in med:
        if a.sjekk_krav_grunner:            # annonser fra forrige kjøring har allerede forklaringen
            a.sjekk_krav_forklaring = forklar_sjekk_krav(a.sjekk_krav_grunner, regler)

    med = sorter(med, naa)
    lagring.skriv_jobs(med, naa, jobs_sti, kildestatus)
    lagring.skriv_filterlogg(logg, naa, logg_sti)
    nye = lagring.skriv_nye(med, naa, nye_sti)
    lagring.skriv_nye_24t(med, naa, nye_24t_sti)
    epost_kilder = [k for k in kilder if hasattr(k, "behandle")]
    uten_karriereside = sorted({s for k in epost_kilder for s in k.kjoring.uten_karriereside
                                if any(a.selskap == s and a.kilde.endswith("(e-postvarsel)") for a in med)}
                               ) if epost_kilder else []
    lagring.skriv_forkastet(_forkastet_rader(forkastede, regler, naa), naa, b.navn, forkastet_sti,
                            epost_rader=[{"tittel": a.tittel, "selskap": a.selskap, "kilde": a.kilde,
                                          "url": a.url, "brudd": [g]} for a, g in epost_forkastet],
                            uten_karriereside=uten_karriereside if epost_kilder else None)
    print(f"Lagret {len(med)} annonser i {jobs_sti} ({len(nye)} nye i denne kjøringen)")
    if epost_kilder:
        _skriv_epostrapport(med, epost_forkastet, uten_karriereside)
    if feilet:
        print(f"OBS: {', '.join(feilet)} feilet – meta.alle_kilder_ok er False.")
    return med


def _skriv_epostrapport(med: list[Annonse], forkastet: list[tuple[Annonse, str]],
                        uten_karriereside: list[str]) -> None:
    """Hvilke e-poststillinger som kom med og hvilke som ble fjernet (til loggen)."""
    fra_epost = [a for a in med if a.kilde.endswith("(e-postvarsel)")]
    print(f"\nFra e-postvarslene: {len(fra_epost)} med, {len(forkastet)} fjernet")
    for a in fra_epost:
        detaljer = f"detaljer fra {a.detaljer_kilde}" if a.detaljer_kilde else "Sjekk frist"
        print(f"  MED: {a.tittel} – {a.selskap or 'Ikke oppgitt'} ({a.kilde}; {detaljer})")
    for a, grunn in forkastet:
        print(f"  UT:  {a.tittel} – {a.selskap or 'Ikke oppgitt'} ({a.kilde}): {grunn}")
    if uten_karriereside:
        print("  Fant ikke karriereside: " + ", ".join(uten_karriereside))


def _kildenavn(kilde) -> str:
    """Kortnavnet til HOPP_OVER: modulnavnet («jobindex») eller kildens eget navn."""
    navn = getattr(kilde, "navn", None) or getattr(kilde, "__name__", None) or kilde.KILDE
    return navn.rsplit(".", 1)[-1].lower()


def _hopp_over() -> set[str]:
    """Kilder som skal hoppes over i denne kjøringen: HOPP_OVER=jobindex (kommaseparert)."""
    return {d.strip().lower() for d in os.environ.get("HOPP_OVER", "").split(",") if d.strip()}


def _forkastet_rader(forkastede: list[tuple[Annonse, str]], regler, naa: datetime) -> list[dict]:
    """Rader til forkastet-rapporten. Samme annonse fra flere kilder (samme nøkkel som
    dedup bruker) blir én rad, med alle kildene, så den ikke står flere ganger."""
    rader: dict[str, dict] = {}
    for a, grunn in forkastede:
        nokkel = lag_nokkel(a)
        if nokkel in rader:
            if a.kilde not in rader[nokkel]["kilde"].split(", "):
                rader[nokkel]["kilde"] += f", {a.kilde}"
            continue
        rader[nokkel] = {"tittel": a.tittel, "selskap": a.selskap, "kilde": a.kilde, "url": a.url,
                         "brudd": alle_brudd(a, regler, naa) or [grunn]}
    return list(rader.values())


def _forrige_annonser(jobs_sti: Path, kilder: list[str], naa: datetime) -> list[Annonse]:
    """Annonsene i forrige jobs.json fra de gitte kildene, uten de som har utløpt."""
    if not jobs_sti.exists():
        return []
    data = json.loads(jobs_sti.read_text(encoding="utf-8"))
    annonser = [Annonse.fra_dict(d) for d in data["annonser"]
                if d["kilde"] in kilder and not er_utlopt(d.get("frist"), naa)]
    for a in annonser:                  # kategorireglene kan være endret siden forrige kjøring
        a.kategori = finn_kategori(a.tittel, a.stillingstype)
    return annonser


def _kategori(grunn: str | None) -> str:
    """Grov kategori til rapporten: «Tittel: «senior»» -> «Tittel» osv."""
    if grunn is None:
        return "Med"
    if grunn.startswith("Arbeidsperiode til"):
        return "Arbeidsperiode etter februar 2027"
    return grunn.split(":")[0]


def _vurder_en(a: Annonse, kilde, regler, klient: Klient, cache: lagring.Detaljcache,
               naa: datetime) -> str | None:
    """Kjører én annonse gjennom løpet. Returnerer grunnen hvis den tas ut, ellers None."""
    # 1. Forfilter: alt vi kan avgjøre uten å åpne annonsesiden.
    if grunn := forfilter(a, regler):
        return grunn
    if er_utlopt(a.frist, naa):
        return "Utløpt"

    # 2. Annonsesiden, hvis kilden trenger den.
    if hasattr(kilde, "hent_detaljer"):
        # Cachenøkkelen tar med kildens versjon, så en endret annonse hentes på nytt.
        nokkel = f"{a.url}#{a.versjon}" if a.versjon else a.url
        detaljer = cache.hent(nokkel, kilde.DETALJ_VERSJON)
        if detaljer is None:
            try:
                # lagre() gir tilbake versjonen uten kontaktopplysninger, så første
                # kjøring og senere kjøringer (fra cachen) bruker nøyaktig samme tekst.
                detaljer = cache.lagre(nokkel, kilde.DETALJ_VERSJON,
                                       kilde.hent_detaljer(a.url, klient))
            except Exception as feil:
                print(f"  Kunne ikke hente {a.url}: {feil}")
                a.kildemerknader.append("Annonsesiden kunne ikke leses")
        if detaljer is not None:
            kilde.berik(a, detaljer)

    # 3. Alle reglene.
    v = vurder(a, regler)
    if not v.med:
        return v.grunn
    # Stedet kan kreve et eget oppslag (The Hub). Det gjøres bare for stillinger som ellers er med.
    if hasattr(kilde, "avklar_sted"):
        if er_utlopt(a.frist, naa):
            return "Utløpt"
        if grunn := kilde.avklar_sted(a, klient, cache):
            return grunn
        v = vurder(a, regler)
        if not v.med:
            return v.grunn
    anvend(a, v)
    if er_utlopt(a.frist, naa):          # fristen kan ha kommet fra annonsesiden
        return "Utløpt"
    return None


def skriv_topp(annonser: list[Annonse], antall: int = 10) -> None:
    print(f"\nDe {min(antall, len(annonser))} øverste:")
    for i, a in enumerate(annonser[:antall], 1):
        frist = "Søk snarest" if a.lopende_frist else vis_frist(a.frist)
        sjekk = "  [Sjekk krav: " + "; ".join(a.sjekk_krav_grunner) + "]" if a.sjekk_krav else ""
        print(f"{i:3}. {a.tittel}\n     {a.selskap or 'Ikke oppgitt'} · {a.sted or 'Ikke oppgitt'} · "
              f"{a.stillingstype or 'Ikke oppgitt'} · {frist} · relevans {a.relevans}{sjekk}")


if __name__ == "__main__":
    # Skriv æøå riktig også når utskriften sendes videre (f.eks. til en fil).
    sys.stdout.reconfigure(encoding="utf-8")
    # sys.argv[1:] er ordene etter «python -m scraper.main», f.eks. ["oslo"].
    valgte = sys.argv[1:] or list(BYER)
    for ukjent in [v for v in valgte if v not in BYER]:
        sys.exit(f"Ukjent by: {ukjent}. Velg blant: {', '.join(BYER)}")
    for by in valgte:
        resultat = kjor(by=by)
        if resultat:
            skriv_topp(resultat)
    # E-postvarslene deles av byene; lageret skrives når alle byene er ferdige.
    epostvarsler.avslutt()
