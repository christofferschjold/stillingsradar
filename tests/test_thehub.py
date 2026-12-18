"""Tester for scraper/sources/thehub.py. RSS-eksemplet er oppdiktet, men har samme format (ingen nettkall)."""

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from scraper import main
from scraper.datoer import OSLO
from scraper.sources import thehub

XML = (Path(__file__).parent / "fixtures" / "thehub.xml").read_bytes()
NAA = datetime(2026, 12, 18, 13, 0, tzinfo=OSLO)
NR = "https://thehub.io/jobs/00000000000000000000000"


def jobb(nr, sted, remote=False, ekstra=()):
    return {"id": f"00000000000000000000000{nr}", "isRemote": remote, "location": {"locality": sted},
            "extraLocations": [{"locality": s} for s in ekstra]}


class FalskKlient:
    """Gir RSS-eksemplet, og API-svar per selskap. Husker alle kallene."""

    def __init__(self, svar=None):
        self.svar, self.kall, self.antall = svar or {}, [], 0

    def hent(self, url, **_):
        self.kall.append(url)
        return SimpleNamespace(content=XML)

    def hent_json(self, url, params=None):
        assert url == thehub.API_URL
        self.kall.append(params["search"])
        return {"docs": self.svar.get(params["search"], [])}


@pytest.fixture
def kjor_hub(tmp_path, monkeypatch):
    def kjor(by, svar):
        klient = FalskKlient(svar)
        monkeypatch.setattr(main, "Klient", lambda: klient)
        med = main.kjor([thehub.lag_kilde(by)], NAA, jobs_sti=tmp_path / f"{by}.json", logg_sti=tmp_path / "l.json",
                        cache_sti=tmp_path / "cache.json", forst_sett_sti=tmp_path / f"f_{by}.json", by=by)
        return {a.url[-1]: a for a in med}, klient.kall
    return kjor


def test_tolk_rss():
    a, b, *_ = alle = thehub.tolk_rss(XML)
    assert len(alle) == 5
    assert (a.tittel, a.selskap, a.kilde, a.url) == ("Finance Student Assistant", "Eksempel ApS", "The Hub", NR + "1")
    assert a.publisert == "2026-12-18"                       # 23:30 GMT er neste dag i Oslo
    assert (a.frist, a.stillingstype) == ("2027-01-15", "Studiejobb")
    assert "Bookkeeping and accounting" in a.tekst and "\n\n" not in a.tekst
    assert b.frist is None and not b.lopende_frist


def test_sted_fra_tittel_og_tekst():
    kilde = thehub.lag_kilde("kobenhavn")
    steder = [a.sted for a in kilde.hent(FalskKlient())]
    assert steder == ["København", None, "Utenfor byen (fra tittelen)", None, None]
    assert thehub.byer_i("Offices in Frederiksberg and Aarhus") == {"kobenhavn", "annet"}


def test_bare_relevante_stillinger_slaas_opp(kjor_hub):
    svar = {"Uklart ApS": [jobb(9, "Aarhus"), jobb(2, "København")], "Remote AS": [jobb(4, "Oslo", remote=True)]}
    med, kall = kjor_hub("kobenhavn", svar)
    assert set(med) == {"1", "2"}                 # 3: Odense, 4: remote med Oslo nevnt først, 5: utvikler
    assert med["2"].sted == "København" and med["2"].kategori == "internship"
    assert med["1"].kategori == "deltid"
    assert kall == [thehub.RSS_URL.format(land="dk"), "Uklart ApS", "Remote AS"]
    # Neste kjøring: stedet ligger i cachen, så bare RSS-kallet gjøres.
    assert kjor_hub("kobenhavn", svar)[1] == [thehub.RSS_URL.format(land="dk")]


def test_remote_vises_bare_i_en_by(kjor_hub):
    med, _ = kjor_hub("oslo", {"Remote AS": [jobb(4, None, remote=True)], "Uklart ApS": [jobb(2, "Bergen")]})
    assert set(med) == {"4"} and med["4"].sted == "Oslo (remote)"


def test_ukjent_sted_er_ute(kjor_hub):
    med, kall = kjor_hub("kobenhavn", {})
    assert set(med) == {"1"}
    assert kall.count("Uklart ApS") == 1 and kall.count("Finance Intern") == 1     # selskap, så tittel
