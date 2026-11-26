"""Lagring: skriver docs/jobs.json (til nettsiden) og data/filterlogg.json (til meg)."""

import json
from datetime import datetime
from pathlib import Path

from scraper.modell import Annonse

ROT = Path(__file__).resolve().parent.parent
JOBS_STI = ROT / "docs" / "jobs.json"
FILTERLOGG_STI = ROT / "data" / "filterlogg.json"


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


def skriv_filterlogg(logg: list[dict], tidspunkt: datetime, sti: Path = FILTERLOGG_STI) -> None:
    """Hva som ble tatt ut eller fikk «Sjekk krav», og hvorfor."""
    _skriv_json(sti, {"tidspunkt": tidspunkt.isoformat(timespec="seconds"), "annonser": logg})
