"""Tester for scraper/tekst.py: normalisering og ordmatching."""

from scraper.tekst import Ordliste, lag_monster, normaliser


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
