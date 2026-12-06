"""Tester for scraper/tolking.py: internship-regelen (punkt 8) og datoer."""

import pytest

from scraper.tolking import er_internship_tittel, iso_dato


@pytest.mark.parametrize("tittel", [
    "Summer Internship 2027",
    "Internships",
    "Business Development Intern",
    "QHSE Interns",
    "Sommerintern i DNB",
    "Sommerinternship 2027",
    "Summer intern – M&A",
    "Intern, Finance",
])
def test_internship_titler(tittel):
    assert er_internship_tittel(tittel)


@pytest.mark.parametrize("tittel", [
    "Internrevisor",
    "Internrevisjon – sommerjobb",
    "Internkontroll og compliance",
    "Internasjonal kundeservice",
    "Intern revisjon – vikariat",           # «intern» betyr her «innad i selskapet»
    "Teamleder Digital arbeidsplass (intern IT)",
    "Praktikant",
    "Sommerjobb i regnskap",
])
def test_ikke_internship_titler(tittel):
    assert not er_internship_tittel(tittel)


def test_iso_dato():
    assert iso_dato("2026-11-20T00:56:47+01:00") == "2026-11-20"
    assert iso_dato("2026-11-21") == "2026-11-21"
    assert iso_dato(None) is None
    assert iso_dato("21.11.2026") is None
