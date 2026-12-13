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
"""

import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from scraper import lagring
from scraper.behandling import dedup, lag_nokkel, sett_forst_sett, sorter
from scraper.byer import BYER
from scraper.datoer import er_utlopt, naa_oslo, vis_frist
from scraper.filtrering import alle_brudd, anvend, forfilter, forklar_sjekk_krav, last_regler, vurder
from scraper.modell import Annonse
from scraper.nett import Klient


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

    for kilde in kilder:
        navn = kilde.KILDE
        print(f"\n== {navn} ==")
        try:
            annonser = kilde.hent(klient)
        except Exception as feil:   # én kilde som feiler, skal ikke stoppe de andre
            print(f"  FEIL: {type(feil).__name__}: {feil}")
            feilet.append(navn)
            kildestatus[navn] = "feil"
            continue
        kildestatus[navn] = "ok"
        totalt_hentet += len(annonser)
        print(f"  Hentet fra lista: {len(annonser)}")
        grunner = Counter()
        for a in annonser:
            grunn = _vurder_en(a, kilde, regler, klient, cache, naa)
            grunner[_kategori(grunn)] += 1
            logg.append({
                "kilde": navn, "tittel": a.tittel, "url": a.url, "frist": a.frist,
                "status": "med" if grunn is None else "ut",
                "grunn": grunn, "sjekk_krav": a.sjekk_krav_grunner,
            })
            if grunn is None:
                med.append(a)
            else:
                forkastede.append((a, grunn))
        for g, antall in grunner.most_common():
            print(f"    {g}: {antall}")

    print(f"\nForespørsler totalt: {klient.antall}  "
          f"(annonsesider: {cache.nye} nye, {cache.treff} fra cache)")
    cache.skriv()
    if totalt_hentet == 0:
        # Alle kildene feilet eller var tomme – trolig en feil hos oss. Behold forrige jobs.json.
        print(f"Ingen annonser hentet fra noen kilde. {jobs_sti.name} er IKKE endret.")
        lagring.skriv_nye([], naa, nye_sti)      # ingen nye nå, så forrige varsel ikke sendes på nytt
        return med

    # Kilder som feilet: behold annonsene deres fra forrige kjøring (hvis ikke utløpt).
    if feilet:
        forrige = _forrige_annonser(jobs_sti, feilet, naa)
        print(f"Beholdt {len(forrige)} annonser fra forrige kjøring for: {', '.join(feilet)}")
        for a in forrige:
            logg.append({"kilde": a.kilde, "tittel": a.tittel, "url": a.url, "frist": a.frist,
                         "status": "med", "grunn": None, "sjekk_krav": [],
                         "merknad": "Fra forrige kjøring (kilden svarte ikke)"})
        med += forrige

    # Dedup på tvers av kilder, stabil id og «først sett».
    med, duplikater = dedup(med)
    logg_per_url = {rad["url"]: rad for rad in logg}
    for beholdt, fjernet in duplikater:
        rad = logg_per_url[fjernet.url]
        rad["status"] = "ut"
        rad["grunn"] = f"Duplikat av {beholdt.kilde}: {beholdt.url}"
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
    lagring.skriv_forkastet(_forkastet_rader(forkastede, regler, naa), naa, b.navn, forkastet_sti)
    print(f"Lagret {len(med)} annonser i {jobs_sti} ({len(nye)} nye i denne kjøringen)")
    if feilet:
        print(f"OBS: {', '.join(feilet)} feilet – meta.alle_kilder_ok er False.")
    return med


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
    return [Annonse.fra_dict(d) for d in data["annonser"]
            if d["kilde"] in kilder and not er_utlopt(d.get("frist"), naa)]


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
