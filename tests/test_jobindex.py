"""Tester for scraper/sources/jobindex.py. Annonsene er oppdiktet (ingen nettkall)."""

import json
import re

import pytest

from scraper.sources import jobindex
from scraper.sources.jobindex import SOK, gjett_type, hent, lag_frist, lag_url, tolk_side


def treff(nr, tittel, **felt):
    return {"headline": tittel, "share_url": f"https://www.jobindex.dk/vis-job/h{nr}", "companytext": "Falsk A/S",
            "area": "1799 København V", "apply_deadline": "2027-01-10T22:59:59Z", "apply_deadline_asap": False,
            "firstdate": "2026-12-17", "is_archived": False,
            "html": "<div><a>Gem job</a><p>Du laver analyser.</p><ul><li>Budget</li></ul></div>", **felt}


def side(*alle):
    data = {"jobsearch": {"app": {"searchResponse": {"hitcount": len(alle), "results": list(alle)}}}}
    return f"<script>var Stash = {json.dumps(data)};\nvar annet = {{}};</script>"


def test_tolker_treff():
    a, = tolk_side(side(treff(1, "Studentermedhjælper  til Finance")))
    assert (a.tittel, a.selskap, a.sted) == ("Studentermedhjælper til Finance", "Falsk A/S", "København V")
    assert (a.frist, a.publisert, a.stillingstype) == ("2027-01-10", "2026-12-17", "Studiejobb")
    assert a.tekst == "Du laver analyser.\nBudget"                 # knappene («Gem job») er ikke med
    assert a.url == "https://www.jobindex.dk/vis-job/h1" and not a.lopende_frist


def test_arkiverte_er_ikke_med_og_asap_er_lopende():
    a, = tolk_side(side(treff(1, "Gammel", is_archived=True),
                        treff(2, "Ny", apply_deadline=None, apply_deadline_asap=True)))
    assert a.tittel == "Ny" and a.frist is None and a.lopende_frist


@pytest.mark.parametrize("utc, frist", [
    ("2027-01-10T22:59:59Z", "2027-01-10"),
    ("2027-01-14T23:00:00Z", "2027-01-14"),                         # midnatt = ut dagen før
    ("2027-01-08T11:00:00Z", "2027-01-08T12:00:00+01:00"),
    ("2027-07-08T10:00:00Z", "2027-07-08T12:00:00+02:00"),          # sommertid
    (None, None)])
def test_frist_i_norsk_tid(utc, frist):
    assert lag_frist(utc) == frist


@pytest.mark.parametrize("tittel, type_", [
    ("Studentermedhjælper til analyse", "Studiejobb"), ("Student Assistant, Finance", "Studiejobb"),
    ("Summer Internship 2027", "Sommerinternship"), ("Sommerpraktik i revision", "Sommerinternship"),
    ("Finance Intern", "Internship"), ("Praktikant til økonomi", "Praktik"), ("Controller", None),
    ("Summer Intern, Finance", "Sommerinternship"), ("Sommerpraktikant", "Sommerinternship"),
    ("Studentermedhjælper til Intern Revision", "Studiejobb"), ("Intern revisor", None)])
def test_type_fra_tittelen(tittel, type_):
    assert gjett_type(tittel) == type_


def test_alle_sok_er_tillatt_i_robots_txt():
    # Reglene i jobindex.dk/robots.txt som gjelder /jobsoegning (17.12.2026).
    for sok in SOK:
        url = lag_url(sok)
        assert url.count("+") <= 1 and "&" not in url and url.count("?") == 1
        assert not re.search(r"page=|geoareaid=|sort=|jobage=|radius=|subid=|companyid=|archive=|flag=", url)
    with pytest.raises(ValueError):
        lag_url("student finance controlling")


def test_samme_annonse_fra_flere_sok_kommer_en_gang(monkeypatch):
    monkeypatch.setattr(jobindex, "SOK", ["a", "b"])

    class Falsk:
        def hent(self, url):
            return type("Svar", (), {"text": side(treff(1, "Student"), treff(2 if url.endswith("a") else 3, "B"))})

    assert [a.url[-2:] for a in hent(Falsk())] == ["h1", "h2", "h3"]


def test_endret_side_gir_feil():
    with pytest.raises(RuntimeError):
        tolk_side("<html>Ingen data</html>")


def test_ett_nytt_forsok_ved_tidsavbrudd(monkeypatch):
    import requests
    monkeypatch.setattr(jobindex.time, "sleep", lambda s: None)
    monkeypatch.setattr(jobindex, "SISTE_TREFF", [])

    class Klient:
        def __init__(self, feil):
            self.feil, self.kall = feil, 0

        def hent(self, url):
            self.kall += 1
            if self.kall <= self.feil:
                raise requests.ReadTimeout("tregt")
            return type("Svar", (), {"text": side(treff(1, "Studentermedhjælper"))})

    k = Klient(1)
    assert len(hent(k)) == 1 and k.kall == len(SOK) + 1
    k = Klient(2)                                   # også det nye forsøket feiler: kilden meldes som feilet
    with pytest.raises(requests.ReadTimeout):
        hent(k)
    assert k.kall == 2
