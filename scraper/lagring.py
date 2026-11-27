"""Lagring: skriver docs/jobs.json (til nettsiden) og data/filterlogg.json (til meg)."""

import json
from datetime import datetime, timedelta
from pathlib import Path

from scraper.modell import Annonse

ROT = Path(__file__).resolve().parent.parent
JOBS_STI = ROT / "docs" / "jobs.json"
FILTERLOGG_STI = ROT / "data" / "filterlogg.json"
CACHE_STI = ROT / "data" / "detaljcache.json"
FORST_SETT_STI = ROT / "data" / "forst_sett.json"

# Oppføringer i cachen som ikke er brukt på så lenge, slettes.
CACHE_LEVETID = timedelta(days=14)


class Detaljcache:
    """Husker det vi har lest fra annonsesider, så hver side bare hentes én gang.

    Fila ser slik ut:
    { "<url>": {"versjon": 1, "hentet": "...", "sist_brukt": "...", "detaljer": {...}} }
    «versjon» er kildens DETALJ_VERSJON: endres tolkingen, øker vi tallet,
    og gamle oppføringer hentes på nytt.
    """

    def __init__(self, naa: datetime, sti: Path = CACHE_STI):
        self.sti = sti
        self.naa = naa
        self.data: dict = json.loads(sti.read_text(encoding="utf-8")) if sti.exists() else {}
        self.treff = 0     # antall hentet fra cachen i denne kjøringen
        self.nye = 0       # antall hentet fra nettet i denne kjøringen

    def hent(self, url: str, versjon: int) -> dict | None:
        """Detaljene for url, eller None hvis de mangler eller er fra en eldre versjon."""
        rad = self.data.get(url)
        if rad is None or rad.get("versjon") != versjon:
            return None
        rad["sist_brukt"] = self.naa.isoformat(timespec="seconds")
        self.treff += 1
        return rad["detaljer"]

    def lagre(self, url: str, versjon: int, detaljer: dict) -> None:
        tid = self.naa.isoformat(timespec="seconds")
        self.data[url] = {"versjon": versjon, "hentet": tid, "sist_brukt": tid, "detaljer": detaljer}
        self.nye += 1

    def skriv(self) -> None:
        """Lagrer cachen og sletter oppføringer som ikke er brukt på CACHE_LEVETID."""
        grense = self.naa - CACHE_LEVETID
        self.data = {url: rad for url, rad in self.data.items()
                     if datetime.fromisoformat(rad["sist_brukt"]) >= grense}
        _skriv_json(self.sti, self.data)


def _skriv_json(sti: Path, data) -> None:
    sti.parent.mkdir(parents=True, exist_ok=True)
    # ensure_ascii=False: æøå skrives som tegn, ikke som æ.
    tekst = json.dumps(data, ensure_ascii=False, indent=2)
    sti.write_text(tekst + "\n", encoding="utf-8", newline="\n")


def skriv_jobs(annonser: list[Annonse], tidspunkt: datetime, sti: Path = JOBS_STI) -> None:
    """Skriver annonsene (bare de offentlige feltene) og tidspunktet for oppdateringen."""
    _skriv_json(sti, {
        "sist_oppdatert": tidspunkt.isoformat(timespec="seconds"),
        "annonser": [a.til_dict() for a in annonser],
    })


def les_forst_sett(sti: Path = FORST_SETT_STI) -> dict:
    """{id: {"forst_sett": ISO, "sist_sett": ISO}} – tom hvis fila ikke finnes ennå."""
    return json.loads(sti.read_text(encoding="utf-8")) if sti.exists() else {}


def skriv_forst_sett(historikk: dict, sti: Path = FORST_SETT_STI) -> None:
    _skriv_json(sti, historikk)


def skriv_filterlogg(logg: list[dict], tidspunkt: datetime, sti: Path = FILTERLOGG_STI) -> None:
    """Hva som ble tatt ut eller fikk «Sjekk krav», og hvorfor."""
    _skriv_json(sti, {"tidspunkt": tidspunkt.isoformat(timespec="seconds"), "annonser": logg})
