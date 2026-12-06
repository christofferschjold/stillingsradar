"""Tester for scraper/behandling.py (dedup, id, først sett og sortering)."""

from datetime import datetime, timedelta

import pytest

from scraper.behandling import dedup, lag_id, lag_nokkel, sett_forst_sett, sorter
from scraper.datoer import OSLO
from scraper.modell import Annonse

NAA = datetime(2026, 12, 1, 12, 0, tzinfo=OSLO)


def annonse(tittel, selskap, kilde="K", url=None, **felt):
    return Annonse(tittel, kilde, url or f"https://{kilde}/{tittel}", selskap=selskap, **felt)


# --- Nøkkel og id ---

@pytest.mark.parametrize("selskap, tittel, nokkel", [
    ("BDO AS", "Summer Intern 2027!", "bdo|summer intern 2027"),
    ("BDO", "Summer intern 2027", "bdo|summer intern 2027"),
    ("SiMi Consulting As", "SiMi Consulting As søker Analytiker", "simi consulting|analytiker"),
    ("EY", "EY søker interns – vinter 2027", "ey|interns vinter 2027"),
    ("Universitetet i Oslo", "Studentmedarbeider ved Infosenteret", "universitetet i oslo|studentmedarbeider ved infosenteret"),
])
def test_lag_nokkel(selskap, tittel, nokkel):
    assert lag_nokkel(annonse(tittel, selskap)) == nokkel


LIVITY = [
    ("Business Development Intern - Jan-Apr 2027", "Livity"),          # Internship Norge
    ("Business Development Intern - Jan-Apr 2027", "Livity"),          # NAV
    ("Business Development Intern – jan–apr 2027", "Livity AS"),       # Internship Norge
    ("Business Development Intern – jan–apr 2027", "Livity AS"),       # NHHS
]


def test_livity_varianter_far_samme_nokkel():
    nokler = {lag_nokkel(annonse(t, s, kilde=f"K{i}")) for i, (t, s) in enumerate(LIVITY)}
    assert nokler == {"livity|business development intern jan apr 2027"}


def test_livity_varianter_slaas_sammen():
    annonser = [annonse(t, s, kilde=f"K{i}", url=f"https://k{i}") for i, (t, s) in enumerate(LIVITY)]
    unike, fjernet = dedup(annonser)
    assert len(unike) == 1 and len(fjernet) == 3


@pytest.mark.parametrize("selskap", ["Livity", "Livity AS", "Livity ASA", "Livity AB", "Livity ApS",
                                     "Livity A/S", "LIVITY as", "Livity Ltd."])
def test_selskapsformer_fjernes(selskap):
    assert lag_nokkel(annonse("Analytiker", selskap)) == "livity|analytiker"


@pytest.mark.parametrize("tittel", ["Analytiker – sommer 2027", "Analytiker - Sommer 2027",
                                    "Analytiker — sommer 2027", "Analytiker: Sommer (2027)!"])
def test_bindestreker_og_tegn_normaliseres(tittel):
    assert lag_nokkel(annonse(tittel, "Firma")) == "firma|analytiker sommer 2027"


def test_uten_selskap_brukes_url():
    assert lag_nokkel(annonse("Sommerjobb", None, url="https://x/1")) == "url|https://x/1"


def test_id_er_stabil_og_kort():
    assert lag_id("bdo|summer intern 2027") == lag_id("bdo|summer intern 2027")
    assert len(lag_id("bdo|summer intern 2027")) == 12
    assert lag_id("bdo|summer intern 2027") != lag_id("bdo|winter intern 2027")


# --- Dedup ---

def test_dedup_beholder_mest_utfylte_og_fyller_hull():
    a = annonse("Sommerjobb 2027", "Firma AS", kilde="A", sted="Oslo", oppstart="Juni 2027")
    b = annonse("Sommerjobb 2027", "Firma", kilde="B", sted="Oslo", frist="2026-12-20",
                stillingstype="Sommerjobb", tekst="Mer tekst")
    unike, fjernet = dedup([a, b])
    assert unike == [b]
    assert fjernet == [(b, a)]
    assert b.oppstart == "Juni 2027"               # hentet fra duplikatet
    assert b.id == lag_id("firma|sommerjobb 2027")


def test_dedup_slaar_sammen_sjekk_krav_grunner():
    a = annonse("Studentmedarbeider", "UiO", kilde="A", tekst="x",
                sjekk_krav=True, sjekk_krav_grunner=["Arbeidsperiode ikke oppgitt"])
    b = annonse("Studentmedarbeider", "UiO", kilde="B",
                sjekk_krav=True, sjekk_krav_grunner=["Tekst: «fast stilling»", "Arbeidsperiode ikke oppgitt"])
    c = annonse("Studentmedarbeider", "UiO", kilde="C")
    (beholdt,), _ = dedup([a, b, c])
    assert beholdt is a
    assert beholdt.sjekk_krav is True
    assert beholdt.sjekk_krav_grunner == ["Arbeidsperiode ikke oppgitt", "Tekst: «fast stilling»"]


def test_dedup_gir_sjekk_krav_selv_om_den_beholdte_ikke_hadde_det():
    a = annonse("Analytiker", "Firma", kilde="A", tekst="x")
    b = annonse("Analytiker", "Firma", kilde="B", sjekk_krav=True, sjekk_krav_grunner=["Sted ikke oppgitt"])
    (beholdt,), _ = dedup([a, b])
    assert beholdt is a and beholdt.sjekk_krav is True


def test_dedup_ved_likhet_beholdes_den_forste():
    a, b = annonse("Analytiker", "Firma", kilde="A"), annonse("Analytiker", "Firma", kilde="B")
    assert dedup([a, b])[0] == [a]


def test_dedup_slaar_ikke_sammen_uten_selskap():
    a = annonse("Sommerjobb", None, kilde="A")
    b = annonse("Sommerjobb", None, kilde="B")
    unike, fjernet = dedup([a, b])
    assert len(unike) == 2 and fjernet == []
    assert a.id != b.id


# --- Først sett ---

def test_forst_sett_ny_og_kjent():
    gammel = (NAA - timedelta(days=3)).isoformat(timespec="seconds")
    historikk = {"kjent": {"forst_sett": gammel, "sist_sett": gammel},
                 "glemt": {"forst_sett": "2026-10-01T00:00:00+02:00", "sist_sett": "2026-10-01T00:00:00+02:00"}}
    kjent, ny = annonse("A", "X"), annonse("B", "Y")
    kjent.id, ny.id = "kjent", "ny"
    ny_historikk = sett_forst_sett([kjent, ny], historikk, NAA)
    assert kjent.forst_sett == gammel               # beholdes
    assert ny.forst_sett == "2026-12-01T12:00:00+01:00"
    assert "glemt" not in ny_historikk              # ikke sett på over 30 dager
    assert ny_historikk["kjent"]["sist_sett"] == "2026-12-01T12:00:00+01:00"


# --- Sortering ---


def lag(navn, frist=None, lopende=False, relevans=0):
    return Annonse(navn, "Test", f"https://{navn}", frist=frist, lopende_frist=lopende, relevans=relevans)


def test_sortering_etter_spec():
    annonser = [
        lag("ingen_frist", relevans=99),
        lag("des_20_lav", "2026-12-20", relevans=1),
        lag("lopende_lav", lopende=True, relevans=1),
        lag("des_20_hoy", "2026-12-20", relevans=9),
        lag("des_20_kl_12", "2026-12-20T12:00:00+01:00", relevans=0),
        lag("des_15", "2026-12-15"),
        lag("lopende_hoy", lopende=True, relevans=5),
        lag("des_7", "2026-12-07", relevans=0),     # innen 7 dager
        lag("des_3", "2026-12-03", relevans=0),     # innen 7 dager
        lag("des_8_kl_12", "2026-12-08T12:00:00+01:00"),   # akkurat 7 dager: med
        lag("des_8", "2026-12-08"),                 # kl. 23:59 = over 7 dager
    ]
    assert [a.tittel for a in sorter(annonser, NAA)] == [
        "des_3", "des_7", "des_8_kl_12",    # 1. frist innen 7 dager, tidligste først
        "lopende_hoy", "lopende_lav",       # 2. løpende (høyest relevans først)
        "des_8", "des_15",                  # 3. resten med fast frist, tidligste først
        "des_20_kl_12",                     #    kl. 12:00 kommer før «uten klokkeslett» (= 23:59)
        "des_20_hoy", "des_20_lav",         #    lik frist: mest relevant først
        "ingen_frist",                      # 4. ingen frist nederst
    ]
