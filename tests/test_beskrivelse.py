"""Tester for den korte beskrivelsen i nye_<by>.json. Alle navn og numre er oppdiktet."""

import pytest

from scraper.beskrivelse import kort_beskrivelse
from scraper.modell import Annonse


def lag(tekst, tittel="Analytiker", selskap="Firma AS"):
    return kort_beskrivelse(Annonse(tittel, "Test", "https://a", selskap=selskap, sted="Oslo", tekst=tekst))


def test_velger_avsnittet_om_arbeidsoppgaver():
    tekst = ("Vi er et stort selskap med mange ansatte.\nArbeidsoppgaver\n• Analysere regnskap og budsjetter\n"
             "• Lage rapporter til ledelsen\nKvalifikasjoner\nBachelor i økonomi")
    assert lag(tekst) == "Analysere regnskap og budsjetter; Lage rapporter til ledelsen"


def test_lopende_tekst_starter_der_arbeidet_beskrives():
    tekst = "Firma ble startet i 1990. Som intern får du jobbe med verdsettelse og analyser av selskaper."
    assert lag(tekst) == "Som intern får du jobbe med verdsettelse og analyser av selskaper."


@pytest.mark.parametrize("tekst", ["", "Bransje: Finans", "Yrke: Kontor / Økonomi\nOmfang: Heltid"])
def test_tom_uten_annonsetekst(tekst):
    assert lag(tekst) == ""


def test_maks_300_tegn():
    assert len(lag("Du får jobbe med analyser av selskaper. " * 30)) <= 300
    lang = lag("Du får jobbe med " + "analyser og " * 60)          # én lang setning
    assert 200 < len(lang) <= 300 and lang.endswith(" …")


@pytest.mark.parametrize("setning", [
    "Du rapporterer til Kari Nordmann i avdelingen.",
    "Kari Nordmann leder teamet.",
    "Teamet ledes av Kari B. Nordmann og har ti ansatte.",
    "Lederen er Anne-Marie van Dijk.",
    "Lederen er KARI NORDMANN.",
    "Ta kontakt med Kari for mer informasjon.",
    "Skriv til kari@firma.no om du lurer på noe.",
    "Lurer du på noe, nås vi på 91 23 45 67.",
])
def test_setninger_med_navn_eller_kontaktinfo_droppes(setning):
    resten = "Du får jobbe med analyser av norske selskaper."
    assert lag(f"{resten} {setning}") == resten
    assert lag(setning) == ""


def test_selskapsnavn_og_fagord_er_ikke_personnavn():
    for setning in ("Som intern i Nordisk Kapital får du jobbe med analyser.",
                    "Du får jobbe hos Peder Aas AS med regnskap og revisjon.",
                    "Vårt Summer Internship gir deg erfaring med analyser."):
        assert lag(setning, selskap="Nordisk Kapital") == setning


def test_setning_delt_av_fet_skrift_limes_sammen():
    tekst = "Som intern får du være med på å utvikle og analysere selskaper som\nholder byen i gang\n. Du lærer mye."
    assert lag(tekst) == ("Som intern får du være med på å utvikle og analysere selskaper som holder byen i gang. "
                          "Du lærer mye.")


def test_tekst_kuttet_av_kilden_faar_ikke_halvt_ord():
    slutt = "Som intern skal du bidra til analyser av selskaper og rappor"
    tekst = "x" * (600 - len(slutt) - 2) + ".\n" + slutt
    assert len(tekst) == 600
    assert lag(tekst + "\nBransje: Finans") == "Som intern skal du bidra til analyser av selskaper og …"
