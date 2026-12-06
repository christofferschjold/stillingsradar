"""Tester for scraper/sources/internshipnorge.py, mot lagrede sider (ingen nettkall)."""

from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from scraper.sources.internshipnorge import berik, presiser_type, tolk_detaljer, tolk_liste

FIXTURES = Path(__file__).parent / "fixtures" / "internshipnorge"
TENIX = ("https://internshipnorge.no/annonse/tenix-summer-internship-i-tenix-2027-bli-med-og-"
         "utvikle-fremtidens-energistyring-frist-29-november-2026")


def les(navn: str) -> BeautifulSoup:
    return BeautifulSoup((FIXTURES / navn).read_text(encoding="utf-8"), "lxml")


@pytest.fixture(scope="module")
def liste():
    return tolk_liste(les("forside.html"))


def test_alle_kortene_leses(liste):
    assert len(liste) == 218
    assert len({a.url for a in liste}) == 218
    assert all(a.tittel and a.url.startswith("https://internshipnorge.no/annonse/") for a in liste)


def test_forste_kort(liste):
    a = liste[0]
    assert a.tittel == "Veridian Analyse søker Analytiker"
    assert a.selskap == "SiMi Consulting As"
    assert a.sted == "Oslo"
    assert a.stillingstype == "Trainee"
    assert a.frist == "2026-11-26"
    assert a.kilde == "Internship Norge"
    assert a.trinn == [5]


def test_tenix(liste):
    a = next(a for a in liste if a.url == TENIX)
    assert a.trinn == [3, 4]
    assert a.stillingstype == "Internship"              # «Internship» i tittelen
    assert a.oppstart == "Sommeren 2027"                 # fra «Summer Internship i Tenix 2027»


@pytest.mark.parametrize("kildetype, tittel, forventet", [
    ("Sommerjobb", "Summer Internship i Tenix 2027", "Internship"),
    ("Sommerjobb", "Sommerintern i DNB", "Internship"),
    ("Sommerjobb", "QHSE Interns", "Internship"),
    ("Sommerjobb", "Internasjonal kundeservice", "Sommerjobb"),   # ikke «intern»
    ("Sommerjobb", "E24 søker sommervikarer", "Sommerjobb"),
    ("Winternship", "Analyst", "Vinterinternship"),
    ("Praksis", "Winternship i PwC", "Vinterinternship"),
    ("Praksis", "QHSE Intern", "Internship"),                      # «intern» som eget ord
    ("Praksis", "Praktikant", "Praksis"),                          # ingen internship-ord
    ("Trainee", "Business Trainees", "Trainee"),
])
def test_presiser_type(kildetype, tittel, forventet):
    assert presiser_type(kildetype, tittel) == forventet


def test_lopende_frist(liste):
    lopende = [a for a in liste if a.lopende_frist]
    assert len(lopende) == 96
    assert all(a.frist is None for a in lopende)


def test_detaljer_fast_frist():
    d = tolk_detaljer(les("annonse_dato.html"))
    assert d["bransje"] == "Ingeniør"
    assert d["fakta"] == {"Søknadsfrist": "29. november 2026", "Passer for": "3.–4. trinn"}
    assert d["beskrivelse"].startswith("Elektriske busser")


def test_publiseringsdato_fra_annonsesiden(liste):
    d = tolk_detaljer(les("annonse_dato.html"))
    assert d["publisert"] == "2026-11-21"                # "datePosted" i JSON-LD
    a = next(a for a in liste if a.url == TENIX)
    berik(a, d)
    assert a.publisert == "2026-11-21"


def test_detaljer_lopende():
    d = tolk_detaljer(les("annonse_lopende.html"))
    assert d["bransje"] == "Annet"
    assert d["fakta"]["Søknadsfrist"] == "Løpende opptak"


def test_berik(liste):
    a = next(a for a in liste if a.url == TENIX)
    berik(a, tolk_detaljer(les("annonse_dato.html")))
    assert a.tekst.startswith("Elektriske busser")
    assert a.tekst.endswith("Bransje: Ingeniør")
    assert a.frist == "2026-11-29"                       # uendret, fra lista
