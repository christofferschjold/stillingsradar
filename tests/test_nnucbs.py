"""Tester for scraper/sources/nnucbs.py, mot lagrede svar fra API-et (ingen nettkall)."""

import json
from pathlib import Path

import pytest

from scraper.sources.nnucbs import finn_oppstart, finn_sted, gjett_selskap, gjett_stillingstype, tolk_post

FIXTURES = Path(__file__).parent / "fixtures" / "nnucbs"


@pytest.fixture(scope="module")
def annonser():
    poster = json.loads((FIXTURES / "poster_aktiv.json").read_text(encoding="utf-8"))
    # Ordbok fra selskap til annonse, så testene under kan slå opp på navn.
    return {a.selskap: a for a in map(tolk_post, poster)}


def test_capgemini(annonser):
    a = annonser["Capgemini Invent"]
    assert a.tittel == "Capgemini Invent Summer Internship 2027"
    assert a.kilde == "NNU CBS"
    assert a.stillingstype == "Sommerinternship"
    assert a.sted == "Oslo/Stavanger"            # fra linjen «Sted: Oslo/Stavanger»
    assert a.kildemerknader == []                # sikkert sted -> ingen merknad
    assert a.oppstart == "Sommeren 2027"         # fra tittelen
    assert a.frist == "2026-11-01"               # «Søknadsfrist: 01.11.26.»
    assert a.url == "https://nnu-cbs.dk/capgemini-invent-summer-internship-2027/"
    assert "management consulting" in a.tekst


def test_ey_frist_uten_aarstall(annonser):
    a = annonser["EY"]
    assert a.stillingstype == "Vinterinternship"
    assert a.sted == "Oslo, Trondheim, Stavanger, Drammen, Hønefoss"   # byer nevnt i teksten
    assert a.kildemerknader == ["Sted gjettet fra byer i teksten"]   # -> «Sjekk krav»
    assert a.oppstart == "Januar 2027"           # «Oppstart er januar 2027»
    # «senest innen torsdag 29. oktober kl. 12.00», publisert 13.10.2026 -> 2026
    assert a.frist == "2026-10-29T12:00:00+01:00"


@pytest.mark.parametrize("tittel, selskap", [
    ("EY søker interns til Elevate@EY i Norge | Vinter 2027", "EY"),
    ("Student og nysgjerrig på revisjon? PwC søker Winter Interns med oppstart januar 2027", "PwC"),
    ("Nysgjerrig på revisjon? Bli summer intern hos BDO i Møre og Romsdal i 2027!", "BDO"),
    ("Capgemini Invent Summer Internship 2027", "Capgemini Invent"),
    ("Spennende muligheter", None),
])
def test_gjett_selskap(tittel, selskap):
    assert gjett_selskap(tittel) == selskap


@pytest.mark.parametrize("tittel, type_", [
    ("PwC søker Winter Interns", "Vinterinternship"),
    ("Summer Internship 2027", "Sommerinternship"),
    ("Sommerjobb i DNB", "Sommerjobb"),
    ("Sommerstudent 2027", "Sommerstudent"),
    ("Internship i Equinor", "Internship"),
    ("Graduate Trainee", "Trainee"),
    ("Analytiker", None),
])
def test_gjett_stillingstype(tittel, type_):
    assert gjett_stillingstype(tittel) == type_


def test_finn_sted():
    assert finn_sted("Om oss\nSted: Oslo\nMer tekst") == ("Oslo", True)
    assert finn_sted("Kontorer i Oslo og Bergen.") == ("Oslo, Bergen", False)
    assert finn_sted("Ingen byer her.") == (None, False)


def test_ey_far_sjekk_krav_for_gjettet_sted(annonser):
    from scraper.filtrering import last_regler, vurder
    v = vurder(annonser["EY"], last_regler())
    assert v.med and "Sted gjettet fra byer i teksten" in v.sjekk_krav_grunner


def test_finn_oppstart_fra_tekst_foran_tittel():
    assert finn_oppstart("Summer Internship 2027", "Oppstart: 4. januar 2027.") == "4. januar 2027"
    assert finn_oppstart("Analytiker", "Ingen datoer.") is None
