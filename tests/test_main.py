"""Tester for hele løpet i scraper/main.py, med falske kilder (ingen nettkall)."""

import json
from datetime import datetime

from scraper.datoer import OSLO
from scraper.main import kjor
from scraper.modell import Annonse

NAA = datetime(2026, 11, 27, 13, 0, tzinfo=OSLO)


def falsk_kilde(klient):
    return [
        Annonse("Summer Internship 2027", "Falsk", "https://a", sted="Oslo", frist="2026-12-15"),
        Annonse("Sommerjobb 2027", "Falsk", "https://b", sted="Oslo", frist="2026-11-01"),
        Annonse("Sommerjobb 2027", "Falsk", "https://c", sted="Bergen"),
        Annonse("Senior Analyst", "Falsk", "https://d", sted="Oslo"),
    ]


def kilde_som_feiler(klient):
    raise ConnectionError("nede")


def test_hele_lopet(tmp_path):
    jobs, logg = tmp_path / "jobs.json", tmp_path / "logg.json"
    med = kjor({"Falsk": falsk_kilde, "Nede": kilde_som_feiler}, NAA, jobs, logg)

    assert [a.url for a in med] == ["https://a"]
    data = json.loads(jobs.read_text(encoding="utf-8"))
    assert data["sist_oppdatert"] == "2026-11-27T13:00:00+01:00"
    assert len(data["annonser"]) == 1
    assert "tekst" not in data["annonser"][0]          # internt felt skal ikke ut

    grunner = {r["url"]: r["grunn"] for r in json.loads(logg.read_text(encoding="utf-8"))["annonser"]}
    assert grunner == {
        "https://a": None,
        "https://b": "Utløpt",
        "https://c": "Ikke Oslo: Bergen",
        "https://d": "Tittel: «senior»",
    }


def test_ingen_annonser_endrer_ikke_jobs_json(tmp_path):
    jobs = tmp_path / "jobs.json"
    kjor({"Nede": kilde_som_feiler}, NAA, jobs, tmp_path / "logg.json")
    assert not jobs.exists()
