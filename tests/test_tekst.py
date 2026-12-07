"""Tester for scraper/tekst.py: normalisering og ordmatching."""

import pytest

from scraper.tekst import Ordliste, lag_monster, masker_kontakt, normaliser


def treffer(ord_: str, tekst: str) -> bool:
    return bool(lag_monster(ord_).search(normaliser(tekst)))


# --- normaliser ---

def test_normaliser_apostrof_og_mellomrom():
    assert normaliser("Master’s  Degree\xa0\nRequired") == "master's degree required"


def test_normaliser_m_og_a():
    assert normaliser("M & A") == "m&a"
    assert normaliser("M&A-analytiker") == "m&a-analytiker"


def test_normaliser_prosent():
    assert normaliser("100% stilling") == "100 % stilling"


def test_normaliser_tom():
    assert normaliser(None) == ""
    assert normaliser("") == ""


# --- hele ord ---

def test_hele_ord_ikke_inne_i_andre_ord():
    assert treffer("intern", "Intern hos BDO")
    assert not treffer("intern", "International Business")
    assert not treffer("lege", "Du får hyggelige kollegaer")
    assert not treffer("sap", "Sapient AS")


def test_store_og_sma_bokstaver():
    assert treffer("sommerjobb", "SOMMERJOBB 2027")


# --- wildcard * ---

def test_wildcard_etter():
    assert treffer("markedsfør*", "Markedsføringsassistent")
    assert treffer("markedsfør*", "markedsfører")


def test_wildcard_foran():
    assert treffer("*ingeniør", "Sivilingeniør")
    assert treffer("*ingeniør", "Ingeniør")
    assert not treffer("*ingeniør", "ingeniørfag")   # * bare der den står


# --- fraser og spesialtegn ---

def test_frase_med_flere_mellomrom_og_linjeskift():
    assert treffer("sosiale medier", "Sosiale\n  medier")


def test_spesialtegn():
    assert treffer("2+ years", "You have 2+ years of experience")
    assert treffer("m&a", "Analyst, M & A")
    assert treffer("master's", "a master’s degree")
    assert treffer("100 % stilling", "Dette er en 100% stilling")


def test_aeoa_grenser():
    assert treffer("rørlegger", "Rørlegger søkes")
    assert treffer("økonomi*", "Økonomiassistent")


# --- Ordliste ---

def test_ordliste_treff_og_forste_treff():
    liste = Ordliste(["finans", "audit", "bank"])
    tekst = normaliser("Audit og bank")
    assert liste.treff(tekst) == ["audit", "bank"]
    assert liste.forste_treff(tekst) == "audit"
    assert liste.forste_treff("ingenting") is None


# --- masker_kontakt (cachen ligger i et offentlig repo) ---

@pytest.mark.parametrize("raa, ren", [
    ("Kontakt kari.nordmann@firma.no.", "Kontakt [e-post fjernet]."),
    ("Ring 22 33 44 55", "Ring [telefon fjernet]"),
    ("tlf. 912 34 567,", "tlf. [telefon fjernet],"),
    ("Mobil: 91234567", "Mobil: [telefon fjernet]"),
    ("+47 91 23 45 67", "[telefon fjernet]"),
    ("+45 12 34 56 78", "[telefon fjernet]"),
])
def test_kontaktopplysninger_maskeres(raa, ren):
    assert masker_kontakt(raa) == ren


@pytest.mark.parametrize("tekst", [
    "Frist 21.06.2027", "2026-11-20T00:56:47+01:00", "Org.nr. 813147882", "Periode 4. januar 2027 til 26. februar 2027",
    "bootstrap@5.2.3", "https://www.finn.no/job/91234567", "Lønn 500 000 kroner", "420 000 ansatte",
])
def test_annet_enn_kontaktopplysninger_beholdes(tekst):
    assert masker_kontakt(tekst) == tekst


def test_masker_kontakt_i_lister_og_ordboker():
    assert masker_kontakt({"a": ["x@y.no", 3], "b": None}) == {"a": ["[e-post fjernet]", 3], "b": None}
