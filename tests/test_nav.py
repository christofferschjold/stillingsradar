"""Tester for scraper/sources/nav.py, med falsk klient og lagrede svar (ingen nettkall)."""

import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from scraper.datoer import OSLO
from scraper.modell import Annonse
from scraper.sources import nav

FIXTURES = Path(__file__).parent / "fixtures" / "nav"
NAA = datetime(2026, 11, 27, 13, 0, tzinfo=OSLO)


@pytest.fixture(autouse=True)
def nullstill_token(monkeypatch):
    # autouse: kjøres før hver test. Tokenet huskes i modulen, så vi nullstiller det.
    monkeypatch.setattr(nav, "_token", None)
    monkeypatch.delenv("NAV_TOKEN", raising=False)


def oppforing(uuid, tittel, kommune="OSLO", status="ACTIVE"):
    return {"_feed_entry": {"uuid": uuid, "title": tittel, "municipal": kommune, "status": status,
                            "businessName": "Firma AS", "sistEndret": "2026-11-20T10:00:00+01:00"}}


class FalskKlient:
    """Later som en Klient: gir ut forhåndslagde feedsider og husker forespørslene."""

    def __init__(self, sider: dict):
        self.sider = sider
        self.kall = []

    def hent(self, url, params=None, headers=None):
        return SimpleNamespace(text="Current public token for Nav Job Vacancy Feed:\neyJabc.def-ghi_jklmnopqrstuvwxyz")

    def hent_json(self, url, params=None, headers=None):
        self.kall.append((url, headers))
        return self.sider[url]


# --- Kandidater ---

def test_kandidatfilter():
    er_kandidat = nav.lag_kandidatfilter()
    f = lambda *a, **k: er_kandidat(oppforing("x", *a, **k)["_feed_entry"])
    assert f("Sommerjobb i regnskap")
    assert f("Sommervikar økonomiavdelingen")        # *vikar* + økonomi*
    assert f("Studentassistent i finans")            # *student* + finans*
    assert f("Summer Internship 2027")               # internship: unntaket avgjøres senere
    assert f("Praksis i regnskap")                   # stillingstype_tittel
    assert f("Sommerjobb i bank", kommune=None)      # ukjent kommune: med, sjekkes senere
    assert not f("Sommerjobb i butikk")              # ingen karriereord
    assert not f("Tilkallingsvikar gaming senter")   # ingen karriereord
    assert not f("Bilmekaniker")
    assert not f("Sommerjobb i regnskap", kommune="BERGEN")
    assert not f("Sommerjobb i regnskap", status="INACTIVE")


def test_oppdater_kandidater_legger_til_og_fjerner():
    kandidater = {"gammel": {"tittel": "Vikar"}, "flyttet": {"tittel": "Vikar"}}
    nav.oppdater_kandidater(kandidater, [
        oppforing("ny", "Sommerjobb i regnskap"),
        oppforing("gammel", "Vikar", status="INACTIVE"),       # stoppet -> fjernes
        oppforing("flyttet", "Vikar", kommune="BERGEN"),       # ikke Oslo lenger -> fjernes
        oppforing("annet", "Bilmekaniker"),
    ], nav.lag_kandidatfilter())
    assert list(kandidater) == ["ny"]
    assert kandidater["ny"]["selskap"] == "Firma AS"


# --- Feeden ---

def test_les_feed_forste_gang_og_fortsettelse(tmp_path):
    sider = {
        nav.BASE + "/api/v1/feed": {"id": "s1", "next_id": "s2", "next_url": "/api/v1/feed/s2",
                                    "items": [oppforing("a", "Sommerjobb i regnskap")]},
        nav.BASE + "/api/v1/feed/s2": {"id": "s2", "next_id": None, "next_url": None,
                                       "items": [oppforing("b", "Vikar i økonomiavdelingen")]},
    }
    klient = FalskKlient(sider)
    sti = tmp_path / "nav_tilstand.json"
    annonser = nav.hent(klient, sti, NAA)

    assert sorted(a.url.split("/")[-1] for a in annonser) == ["a", "b"]
    assert all(a.kilde == "NAV / arbeidsplassen.no" and a.sted == "Oslo" for a in annonser)
    # Første kall starter 60 dager tilbake; tokenet sendes med.
    url, hoder = klient.kall[0]
    assert hoder["If-Modified-Since"] == "Mon, 28 Sep 2026 13:00:00 +0200"
    assert hoder["Authorization"] == "Bearer eyJabc.def-ghi_jklmnopqrstuvwxyz"
    tilstand = json.loads(sti.read_text(encoding="utf-8"))
    assert tilstand["neste_url"] == "/api/v1/feed/s2"     # siste side leses på nytt neste gang

    # Neste kjøring: fortsetter fra siste side, uten If-Modified-Since.
    klient2 = FalskKlient(sider)
    nav.hent(klient2, sti, NAA)
    assert [k[0] for k in klient2.kall] == [nav.BASE + "/api/v1/feed/s2"]
    assert "If-Modified-Since" not in klient2.kall[0][1]


def test_eget_token_fra_miljovariabel(monkeypatch):
    monkeypatch.setenv("NAV_TOKEN", "mitt-token")
    assert nav.hent_token(FalskKlient({})) == "mitt-token"


# --- Detaljene ---

@pytest.fixture
def detaljer():
    return nav.tolk_detaljer(json.loads((FIXTURES / "entry_oslo.json").read_text(encoding="utf-8")))


def test_tolk_detaljer(detaljer):
    assert detaljer["arbeidsgiver"] == "Ringen Bilverksted As"
    assert detaljer["steder"] == ["Oslo"]
    assert detaljer["type"] == "Fast"
    assert detaljer["frist"] == "Snarest"
    assert detaljer["oppstart"] == "Etter avtale"
    assert detaljer["yrke"] == ["Håndverkere / Mekaniker"]
    assert detaljer["beskrivelse"].startswith("Er du en dyktig")


def test_berik(detaljer):
    a = Annonse("Bilmekaniker", nav.KILDE, "https://arbeidsplassen.nav.no/stillinger/stilling/x", sted="Oslo")
    nav.berik(a, detaljer)
    assert a.lopende_frist is True and a.frist is None      # «Snarest»
    assert a.stillingstype == "Fast"
    assert a.oppstart == "Etter avtale"
    assert a.fast_stilling is True                          # «Fast» -> utelukkes i filtreringen
    assert a.kildemerknader == []
    assert a.bransje == "Mekaniker"                          # nivå 2 av yrkeskategorien
    assert "Yrke: Håndverkere / Mekaniker" in a.tekst


@pytest.mark.parametrize("tittel, fast", [
    ("Forretningsutvikler (vikariat)", False),
    ("Midlertidig stilling som rådgiver", False),
    ("Toårig engasjement rådgiver", False),
    ("Forretningsutvikler", True),
])
def test_fast_ignoreres_naar_tittelen_sier_midlertidig(detaljer, tittel, fast):
    a = Annonse(tittel, nav.KILDE, "https://arbeidsplassen.nav.no/stillinger/stilling/x")
    nav.berik(a, detaljer)                     # detaljene har type «Fast»
    assert a.fast_stilling is fast


def test_publiseringsdato(detaljer):
    assert detaljer["publisert"] == "2026-11-20T00:56:47+01:00"
    a = Annonse("Sommerjobb i regnskap", nav.KILDE, "https://arbeidsplassen.nav.no/stillinger/stilling/x")
    nav.berik(a, detaljer)
    assert a.publisert == "2026-11-20"


def test_bransje_er_bare_forste_yrkeskategori(detaljer):
    d = dict(detaljer, yrke=["Bygg og anlegg / Andre ingeniører",
                             "Kontor og økonomi / Økonomi, statistikk og regnskap"])
    a = Annonse("Summer Internship 2027", nav.KILDE, "https://arbeidsplassen.nav.no/stillinger/stilling/x")
    nav.berik(a, d)
    assert a.bransje == "Andre ingeniører"      # ikke økonomi fra kategori nr. 2


def test_gamle_kandidater_ryddes_bort(tmp_path):
    sti = tmp_path / "nav_tilstand.json"
    nav.skriv_tilstand({"neste_url": "/api/v1/feed/s9", "kandidater": {
        "gammel": {"tittel": "Tilkallingsvikar gaming senter", "selskap": "X", "kommune": "OSLO",
                   "sist_endret": "2026-11-20T10:00:00+01:00"},
        "god": {"tittel": "Sommerjobb i regnskap", "selskap": "Y", "kommune": "OSLO",
                "sist_endret": "2026-11-20T10:00:00+01:00"}}}, sti)
    sider = {nav.BASE + "/api/v1/feed/s9": {"id": "s9", "next_id": None, "items": []}}
    annonser = nav.hent(FalskKlient(sider), sti, NAA)
    assert [a.url.split("/")[-1] for a in annonser] == ["god"]


@pytest.mark.parametrize("nav_type, tittel, forventet", [
    ("Sesong", "Summer Internship 2027", "Internship"),
    ("Engasjement", "Winter Interns", "Internship"),
    ("Annet", "Internship i Oslo kommune", "Internship"),
    ("Sesong", "Sommervikar i barnehage", "Sommerjobb"),
    ("Vikariat", "Vikar resepsjon", "Vikariat"),
    (None, "Kontormedarbeider", None),
])
def test_presiser_type(nav_type, tittel, forventet):
    assert nav.presiser_type(nav_type, tittel) == forventet


@pytest.mark.parametrize("raa, ren", [
    ("2026-12-15T00:00:00", "2026-12-15"),
    ("2026-12-15T00:00:00+01:00", "2026-12-15"),
    ("2026-12-15T12:00:00", "2026-12-15T12:00:00"),
    ("Snarest", "Snarest"),
    (None, None),
])
def test_ren_frist(raa, ren):
    assert nav._ren_frist(raa) == ren


def test_ekte_feedside_har_forventet_form():
    side = json.loads((FIXTURES / "feed_side.json").read_text(encoding="utf-8"))
    assert {"id", "next_id", "next_url", "items"} <= set(side)
    assert all({"uuid", "status", "title", "municipal", "sistEndret"} <= set(i["_feed_entry"])
               for i in side["items"])
