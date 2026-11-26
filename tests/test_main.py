"""Tester for hele løpet i scraper/main.py, med falske kilder (ingen nettkall)."""

import json
from datetime import datetime
from types import SimpleNamespace

from scraper.datoer import OSLO
from scraper.main import kjor
from scraper.modell import Annonse

NAA = datetime(2026, 11, 27, 13, 0, tzinfo=OSLO)


def lag_liste():
    return [
        Annonse("Summer Internship 2027", "Falsk", "https://a", sted="Oslo", frist="2026-12-15"),
        Annonse("Sommerjobb 2027", "Falsk", "https://b", sted="Oslo", frist="2026-11-01"),
        Annonse("Sommerjobb 2027", "Falsk", "https://c", sted="Bergen"),
        Annonse("Senior Analyst", "Falsk", "https://d", sted="Oslo"),
        Annonse("Analytiker", "Falsk", "https://e", sted="Oslo", lopende_frist=True),
    ]


# SimpleNamespace lager et enkelt objekt med attributter – her later det som en kildemodul.
def falsk_kilde(detaljer_feiler=False):
    hentet = []          # husker hvilke annonsesider som ble «hentet»

    def hent_detaljer(url, klient):
        hentet.append(url)
        if detaljer_feiler:
            raise ConnectionError("nede")
        # Annonse e blir et internship først når vi har lest annonsesiden.
        return {"tekst": "Internship i finans." if url == "https://e" else ""}

    def berik(a, d):
        a.tekst = d["tekst"]

    kilde = SimpleNamespace(KILDE="Falsk", hent=lambda k: lag_liste(), DETALJ_VERSJON=1,
                            hent_detaljer=hent_detaljer, berik=berik)
    return kilde, hentet


def kilde_som_feiler():
    def hent(klient):
        raise ConnectionError("nede")
    return SimpleNamespace(KILDE="Nede", hent=hent)


def stier(tmp_path):
    return dict(jobs_sti=tmp_path / "jobs.json", logg_sti=tmp_path / "logg.json",
                cache_sti=tmp_path / "cache.json")


def test_hele_lopet(tmp_path):
    kilde, hentet = falsk_kilde()
    med = kjor([kilde, kilde_som_feiler()], NAA, **stier(tmp_path))

    # Sortert: løpende frist først.
    assert [a.url for a in med] == ["https://e", "https://a"]
    # Annonsesiden hentes bare for annonser som består forfilteret og ikke er utløpt.
    assert hentet == ["https://a", "https://e"]

    data = json.loads((tmp_path / "jobs.json").read_text(encoding="utf-8"))
    assert data["sist_oppdatert"] == "2026-11-27T13:00:00+01:00"
    assert len(data["annonser"]) == 2
    assert "tekst" not in data["annonser"][0]          # internt felt skal ikke ut

    grunner = {r["url"]: r["grunn"] for r in json.loads((tmp_path / "logg.json").read_text(encoding="utf-8"))["annonser"]}
    assert grunner == {
        "https://a": None,
        "https://b": "Utløpt",
        "https://c": "Ikke Oslo: Bergen",
        "https://d": "Tittel: «senior»",
        "https://e": None,
    }


def test_cache_brukes_neste_gang(tmp_path):
    kilde, hentet = falsk_kilde()
    kjor([kilde], NAA, **stier(tmp_path))
    kjor([kilde], NAA, **stier(tmp_path))
    assert hentet == ["https://a", "https://e"]         # andre kjøring: alt fra cachen


def test_annonseside_som_feiler_gir_sjekk_krav(tmp_path):
    kilde, _ = falsk_kilde(detaljer_feiler=True)
    med = kjor([kilde], NAA, **stier(tmp_path))
    a = next(a for a in med if a.url == "https://a")
    assert "Annonsesiden kunne ikke leses" in a.sjekk_krav_grunner


def test_ingen_annonser_endrer_ikke_jobs_json(tmp_path):
    kjor([kilde_som_feiler()], NAA, **stier(tmp_path))
    assert not (tmp_path / "jobs.json").exists()
