"""Hovedprogrammet. Kjøres med:  python -m scraper.main

Løpet for hver kilde: hent -> tittelforfilter -> filtrer -> fjern utløpte -> lagre.
(Dedup, id, sortering og «først sett» kommer i fase 6.)
"""

import sys
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from scraper import lagring
from scraper.datoer import er_utlopt, naa_oslo
from scraper.filtrering import anvend, forfilter_tittel, last_regler, vurder
from scraper.modell import Annonse
from scraper.nett import Klient
from scraper.sources import nnucbs

# Kildene som skal kjøres: navn -> hent-funksjon. Nye kilder legges til her.
KILDER: dict[str, Callable[[Klient], list[Annonse]]] = {
    nnucbs.KILDE: nnucbs.hent,
}


def kjor(kilder=KILDER, naa: datetime | None = None,
         jobs_sti: Path = lagring.JOBS_STI, logg_sti: Path = lagring.FILTERLOGG_STI) -> list[Annonse]:
    """Kjører hele løpet og returnerer annonsene som ble lagret."""
    naa = naa or naa_oslo()
    regler = last_regler()
    klient = Klient()
    med: list[Annonse] = []
    logg: list[dict] = []
    totalt_hentet = 0

    for navn, hent in kilder.items():
        print(f"\n== {navn} ==")
        try:
            annonser = hent(klient)
        except Exception as feil:   # én kilde som feiler, skal ikke stoppe de andre
            print(f"  FEIL: {type(feil).__name__}: {feil}")
            continue
        totalt_hentet += len(annonser)
        grunner = Counter()

        for a in annonser:
            if grunn := forfilter_tittel(a.tittel, regler):
                v_grunn = grunn
            else:
                v = vurder(a, regler)
                if not v.med:
                    v_grunn = v.grunn
                else:
                    anvend(a, v)
                    v_grunn = "Utløpt" if er_utlopt(a.frist, naa) else None

            grunner["Med" if v_grunn is None else v_grunn.split(":")[0]] += 1
            logg.append({
                "kilde": navn, "tittel": a.tittel, "url": a.url, "frist": a.frist,
                "status": "med" if v_grunn is None else "ut",
                "grunn": v_grunn, "sjekk_krav": a.sjekk_krav_grunner,
            })
            if v_grunn is None:
                med.append(a)

        print(f"  Hentet: {len(annonser)}")
        for grunn, antall in grunner.most_common():
            print(f"    {grunn}: {antall}")

    print(f"\nForespørsler totalt: {klient.antall}")
    if totalt_hentet == 0:
        # Alle kildene feilet eller var tomme – trolig en feil hos oss. Behold forrige jobs.json.
        print("Ingen annonser hentet fra noen kilde. docs/jobs.json er IKKE endret.")
        return med

    lagring.skriv_jobs(med, naa, jobs_sti)
    lagring.skriv_filterlogg(logg, naa, logg_sti)
    print(f"Lagret {len(med)} annonser i {jobs_sti}")
    return med


if __name__ == "__main__":
    # Skriv æøå riktig også når utskriften sendes videre (f.eks. til en fil).
    sys.stdout.reconfigure(encoding="utf-8")
    kjor()
