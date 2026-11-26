"""Hovedprogrammet. Kjøres med:  python -m scraper.main

Løpet for hver kilde:
  hent lista -> forfilter (tittel, sted, utløpt) -> hent annonsesiden (med cache)
  -> filtrer -> sorter -> lagre.
(Dedup, id og «først sett» kommer i fase 6.)

En kilde er en modul i scraper/sources/ med:
  KILDE                       navnet som vises på nettsiden
  hent(klient)                -> list[Annonse] fra listesiden
og valgfritt (hvis lista ikke har alt vi trenger):
  DETALJ_VERSJON              versjonsnummer for cachen
  hent_detaljer(url, klient)  -> dict fra annonsesiden
  berik(annonse, detaljer)    legger detaljene inn i annonsen
"""

import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from scraper import lagring
from scraper.behandling import sorter
from scraper.datoer import er_utlopt, naa_oslo, vis_frist
from scraper.filtrering import anvend, forfilter, last_regler, vurder
from scraper.modell import Annonse
from scraper.nett import Klient
from scraper.sources import internshipnorge, nav, nhhs, nnucbs

# Kildene som skal kjøres. Nye kilder legges til her.
KILDER = [nnucbs, internshipnorge, nhhs, nav]


def kjor(kilder=KILDER, naa: datetime | None = None,
         jobs_sti: Path = lagring.JOBS_STI, logg_sti: Path = lagring.FILTERLOGG_STI,
         cache_sti: Path = lagring.CACHE_STI) -> list[Annonse]:
    """Kjører hele løpet og returnerer annonsene som ble lagret."""
    naa = naa or naa_oslo()
    regler = last_regler()
    klient = Klient()
    cache = lagring.Detaljcache(naa, cache_sti)
    med: list[Annonse] = []
    logg: list[dict] = []
    totalt_hentet = 0

    for kilde in kilder:
        navn = kilde.KILDE
        print(f"\n== {navn} ==")
        try:
            annonser = kilde.hent(klient)
        except Exception as feil:   # én kilde som feiler, skal ikke stoppe de andre
            print(f"  FEIL: {type(feil).__name__}: {feil}")
            continue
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
        for g, antall in grunner.most_common():
            print(f"    {g}: {antall}")

    print(f"\nForespørsler totalt: {klient.antall}  "
          f"(annonsesider: {cache.nye} nye, {cache.treff} fra cache)")
    cache.skriv()
    if totalt_hentet == 0:
        # Alle kildene feilet eller var tomme – trolig en feil hos oss. Behold forrige jobs.json.
        print("Ingen annonser hentet fra noen kilde. docs/jobs.json er IKKE endret.")
        return med

    med = sorter(med, naa)
    lagring.skriv_jobs(med, naa, jobs_sti)
    lagring.skriv_filterlogg(logg, naa, logg_sti)
    print(f"Lagret {len(med)} annonser i {jobs_sti}")
    return med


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
                detaljer = kilde.hent_detaljer(a.url, klient)
                cache.lagre(nokkel, kilde.DETALJ_VERSJON, detaljer)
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
    skriv_topp(kjor())
