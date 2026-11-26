"""Tester for scraper/sources/nhhs.py, mot lagrede sider (ingen nettkall)."""

from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from scraper.sources.nhhs import berik, lag_sted, lag_trinn, presiser_type, tolk_detaljer, tolk_liste

FIXTURES = Path(__file__).parent / "fixtures" / "nhhs"
BASE = "https://www.nu.nhhs.no/jobs/"


def les(navn: str) -> BeautifulSoup:
    return BeautifulSoup((FIXTURES / navn).read_text(encoding="utf-8"), "lxml")


@pytest.fixture(scope="module")
def liste():
    # Ordbok fra jobb-id (fra URL-en) til annonse.
    return {a.url.split("/")[-2]: a for a in tolk_liste(les("liste.html"))}


def test_alle_radene_leses(liste):
    assert len(liste) == 23


def test_bcg_internship(liste):
    a = liste["1999"]
    assert a.url == BASE + "1999/details"
    assert a.tittel == "Visiting Associate, Internship, Norway"
    assert a.selskap == "Boston Consulting Group"
    assert a.sted == "Oslo"
    assert a.stillingstype == "Internship"
    assert a.frist == "2026-12-31"
    assert a.trinn == [2, 3, 4]
    assert a.tekst == "Bransje: Consulting"


def test_bdo_sommerinternship(liste):
    a = liste["2129"]
    assert a.stillingstype == "Sommerinternship"
    assert a.sted == "Møre og Romsdal"
    assert a.trinn == [3, 4, 5]                 # minyear 3, ingen maxyear


def test_utland_og_manglende_trinn(liste):
    assert liste["2104"].sted == "Paris, France"
    assert liste["2111"].sted == "Oslo"         # tomt land
    assert liste["2111"].trinn == []
    assert liste["2111"].stillingstype == "Heltid"


@pytest.mark.parametrize("by, region, land, sted", [
    ("Oslo", "", "Norway", "Oslo"),
    ("Paris", "Oslo", "France", "Paris, France"),
    ("", "Vestland", "Norway", "Vestland"),
    ("", "", "Norway", "Norge"),
    ("", "", "", None),
])
def test_lag_sted(by, region, land, sted):
    assert lag_sted(by, region, land) == sted


@pytest.mark.parametrize("lav, hoy, trinn", [
    ("3", "", [3, 4, 5]), ("5", "5", [5]), ("", "3", [1, 2, 3]), ("", "", []),
])
def test_lag_trinn(lav, hoy, trinn):
    assert lag_trinn(lav, hoy) == trinn


@pytest.mark.parametrize("kildetype, tittel, forventet", [
    ("internship", "Bli summer intern hos BDO", "Sommerinternship"),
    ("internship", "Winter Internship", "Vinterinternship"),
    ("internship", "GTM - Internship hos Watchdog", "Internship"),
    ("full-time", "Associate", "Heltid"),
    ("part-time", "Økonomimedarbeider", "Deltid"),
    ("contract", "Sesongstilling", "Kontrakt"),
    ("", "Noe", None),
])
def test_presiser_type(kildetype, tittel, forventet):
    assert presiser_type(kildetype, tittel) == forventet


def test_detaljer():
    d = tolk_detaljer(les("annonse.html"))
    assert d["beskrivelse"].startswith("Who We Are")
    # «Workload», «Entry date» og «Functional Area» er «—» og tas ikke med.
    assert d["fakta"] == {
        "Application Deadline": "31.12.2026",
        "Industry": "Consulting",
        "Job type": "Internship",
        "Region": "Oslo, Norway",
    }


def test_berik(liste):
    a = liste["1999"]
    berik(a, tolk_detaljer(les("annonse.html")))
    assert a.tekst.startswith("Who We Are")
    assert a.tekst.endswith("Bransje: Consulting")
    assert a.oppstart is None                   # ingen «Entry date» og ingen sesong i tittelen
