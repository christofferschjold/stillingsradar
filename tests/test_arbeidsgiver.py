"""Tester for oppslaget hos arbeidsgiverne (scraper/arbeidsgiver.py), med en falsk nettklient."""

import json

import requests

from scraper import arbeidsgiver as ag


class Svar:
    def __init__(self, url, tekst, type_="text/html"):
        self.url, self.text, self.headers = url, tekst, {"content-type": type_}

    def json(self):
        return json.loads(self.text)


class FalskKlient:
    """Svarer fra en ordbok {url: tekst}. Ukjente adresser gir 404; verter i `nede` svarer ikke."""

    def __init__(self, sider: dict, nede: set = frozenset()):
        self.sider, self.nede, self.hentet = sider, nede, []

    def hent(self, url, params=None, headers=None):
        self.hentet.append(url)
        vert = url.split("/")[2]
        if vert in self.nede:
            raise requests.ConnectionError("finnes ikke")
        if url not in self.sider:
            svar = requests.Response()
            svar.status_code = 404
            raise requests.HTTPError(response=svar)
        tekst = self.sider[url]
        return Svar(url, tekst, "application/json" if tekst.lstrip().startswith(("{", "[")) else "text/html")

    def hent_json(self, url, params=None, headers=None):
        return self.hent(url).json()


def test_tittel_og_selskap():
    assert ag.tittel_lik("Summer Analyst 2027", "Summer Analyst – 2027")
    assert ag.tittel_lik("Studentermedhjælper i Finance", "studentermedhjælper i finance")
    assert not ag.tittel_lik("Summer Analyst", "Summer Associate")
    assert not ag.tittel_lik("Controller", "Financial Controller Intern")
    assert ag.selskap_likt("Copenhagen Airports A/S", "Copenhagen Airports")
    assert ag.selskap_likt("NTG | Nordic Transport Group A/S", "NTG Nordic Transport Group")
    assert ag.selskap_likt("Elkem", "Elkem ASA")
    assert not ag.selskap_likt("DNB", "DNB Eiendom")       # for kort til å regnes som del av et lengre navn
    assert not ag.selskap_likt("Equinor", "Aker")


def test_karrieresider_yaml_beholder_kommentarer(tmp_path):
    sti = tmp_path / "karrieresider.yaml"
    sti.write_text("# Mine egne\n\"Eksempel AS\": https://eksempel.no/jobb\n", encoding="utf-8")
    ag.lagre_karriereside("Ny Bedrift: Norge AS", "https://ny.no/karriere", sti)
    ag.lagre_karriereside("Eksempel AS", "https://annen.no", sti)          # finnes fra før: endres ikke
    tekst = sti.read_text(encoding="utf-8")
    assert tekst.startswith("# Mine egne\n")
    assert ag.les_karrieresider(sti) == {"eksempel": "https://eksempel.no/jobb",
                                         "ny bedrift norge": "https://ny.no/karriere"}


def test_robots_respekteres():
    klient = FalskKlient({"https://www.eksempel.no/robots.txt": "User-agent: *\nDisallow: /karriere\n"})
    r = ag.Robots(klient)
    assert r.tillatt("https://www.eksempel.no/")
    assert not r.tillatt("https://www.eksempel.no/karriere/stilling-1")
    assert r.tillatt("https://annen.no/jobs")                     # ingen robots.txt (404) = tillatt
    assert not ag.Robots(FalskKlient({}, nede={"borte.no"})).tillatt("https://borte.no/")
    # LinkedIn, FINN og søkemotorer hentes aldri, uansett robots.txt.
    for url in ("https://www.linkedin.com/jobs/view/1", "https://www.finn.no/job/ad/1",
                "https://www.google.com/search?q=x"):
        assert not r.tillatt(url)
    assert not any("linkedin" in u or "finn.no" in u or "google" in u for u in klient.hentet)


FORSIDE = """<html><head><title>Eksempel Kapital – forsiden</title></head><body>
<a href="/om-oss">Om oss</a> <a href="/karriere">Karriere</a></body></html>"""
KARRIERE = """<html><body><h1>Ledige stillinger</h1>
<ul><li><a href="/karriere/summer-analyst-2027">Summer Analyst 2027 Oslo · Søknadsfrist 15.01.2027</a></li>
<li><a href="/karriere/controller">Controller</a></li></ul></body></html>"""
ANNONSE = """<html><head><script type="application/ld+json">{"@context": "https://schema.org",
"@type": "JobPosting", "title": "Summer Analyst 2027", "validThrough": "2027-01-15",
"description": "&lt;p&gt;Vi søker summer analysts. Kontakt ola@eksempel.no eller 912 34 567.&lt;/p&gt;",
"hiringOrganization": {"name": "Eksempel Kapital ASA"}}</script></head><body><h1>Summer Analyst 2027</h1></body></html>"""


def test_finner_stillingen_paa_eget_domene(tmp_path):
    klient = FalskKlient({
        "https://www.eksempelkapital.no/": FORSIDE,
        "https://www.eksempelkapital.no/karriere": KARRIERE,
        "https://www.eksempelkapital.no/karriere/summer-analyst-2027": ANNONSE,
    }, nede={"api.lever.co", "boards-api.greenhouse.io", "api.smartrecruiters.com",
             "eksempelkapital.teamtailor.com"})
    oppslag = ag.Arbeidsgiveroppslag(klient, sti=tmp_path / "karrieresider.yaml")
    svar = oppslag.finn("Eksempel Kapital ASA", "Summer Analyst 2027", "oslo")
    assert svar.funn is not None
    assert svar.funn.url == "https://www.eksempelkapital.no/karriere/summer-analyst-2027"
    assert svar.funn.frist == "2027-01-15"
    assert "ola@eksempel.no" not in svar.funn.tekst and "912 34 567" not in svar.funn.tekst
    # Adressen huskes til neste gang.
    assert ag.les_karrieresider(tmp_path / "karrieresider.yaml") == {
        "eksempel kapital": "https://www.eksempelkapital.no/karriere"}

    # Neste gang går vi rett til lista.
    klient.hentet.clear()
    oppslag2 = ag.Arbeidsgiveroppslag(klient, sti=tmp_path / "karrieresider.yaml")
    assert oppslag2.finn("Eksempel Kapital ASA", "Summer Analyst 2027", "oslo").funn is not None
    assert "https://www.eksempelkapital.no/" not in klient.hentet


def test_usikkert_treff_brukes_ikke(tmp_path):
    # Samme domene, men forsiden er et annet selskap: ikke riktig arbeidsgiver.
    klient = FalskKlient({"https://www.eksempelkapital.no/": "<html><title>Bilverksted</title></html>"},
                         nede={"api.lever.co", "boards-api.greenhouse.io", "api.smartrecruiters.com",
                               "eksempelkapital.teamtailor.com", "www.eksempelkapital.com"})
    svar = ag.Arbeidsgiveroppslag(klient, sti=tmp_path / "k.yaml").finn("Eksempel Kapital", "Summer Analyst", "oslo")
    assert svar.funn is None and svar.liste_url is None
    # Lista finnes, men tittelen stemmer ikke tydelig: ingen detaljer.
    klient = FalskKlient({"https://www.eksempelkapital.no/": FORSIDE,
                          "https://www.eksempelkapital.no/karriere": KARRIERE},
                         nede={"api.lever.co", "boards-api.greenhouse.io", "api.smartrecruiters.com",
                               "eksempelkapital.teamtailor.com"})
    svar = ag.Arbeidsgiveroppslag(klient, sti=tmp_path / "k2.yaml").finn("Eksempel Kapital", "Summer Associate", "oslo")
    assert svar.funn is None and svar.liste_url == "https://www.eksempelkapital.no/karriere"


def test_greenhouse_api(tmp_path):
    data = {"jobs": [{"title": "Student Assistant – Group Finance", "absolute_url": "https://boards.greenhouse.io/eks/jobs/1",
                      "content": "&lt;p&gt;Application deadline: 10 January 2027&lt;/p&gt;"}]}
    klient = FalskKlient({"https://boards-api.greenhouse.io/v1/boards/eksempeltransport/jobs?content=true": json.dumps(data)})
    svar = ag.Arbeidsgiveroppslag(klient, sti=tmp_path / "k.yaml").finn(
        "Eksempel Transport A/S", "Student Assistant - Group Finance", "kobenhavn")
    assert svar.funn.url == "https://boards.greenhouse.io/eks/jobs/1"
    assert svar.funn.frist == "2027-01-10"


# ---------------------------------------------------------------- JavaScript-lister (nettleser)

class FalskNettleser:
    """Som scraper.nettleser.Nettleser, men svarer fra en ordbok {url: (endelig url, html)}."""

    def __init__(self, sider: dict):
        self.sider, self.aapnet = sider, []

    def hent_html(self, url):
        self.aapnet.append(url)
        return self.sider.get(url)

    def lukk(self):
        pass


TOM_LISTE = """<html><body><h1>Ledige stillinger</h1><div id="app">Laster …</div></body></html>"""
NEDE = {"api.lever.co", "boards-api.greenhouse.io", "api.smartrecruiters.com", "eksempelkapital.teamtailor.com"}


def test_javascript_liste_bare_naar_vanlig_henting_ikke_gir_stillingen(tmp_path):
    basis = "https://www.eksempelkapital.no"
    klient = FalskKlient({f"{basis}/": FORSIDE, f"{basis}/karriere": TOM_LISTE,
                          f"{basis}/karriere/summer-analyst-2027": ANNONSE}, nede=NEDE)
    nettleser = FalskNettleser({f"{basis}/karriere": (f"{basis}/karriere", KARRIERE)})
    oppslag = ag.Arbeidsgiveroppslag(klient, sti=tmp_path / "k.yaml", nettleser=nettleser)
    svar = oppslag.finn("Eksempel Kapital ASA", "Summer Analyst 2027", "oslo")
    assert svar.funn is not None and svar.funn.frist == "2027-01-15"
    assert nettleser.aapnet == [f"{basis}/karriere"]        # bare lista; annonsen ble hentet vanlig
    assert oppslag.js_treff == 1 and oppslag.js_sider == 1
    # Samme regel for sikre treff: en annen tittel gir ingen detaljer, også etter JavaScript.
    oppslag2 = ag.Arbeidsgiveroppslag(klient, sti=tmp_path / "k2.yaml", nettleser=nettleser)
    assert oppslag2.finn("Eksempel Kapital ASA", "Summer Associate", "oslo").funn is None


def test_nettleseren_brukes_ikke_naar_vanlig_henting_virker(tmp_path):
    basis = "https://www.eksempelkapital.no"
    klient = FalskKlient({f"{basis}/": FORSIDE, f"{basis}/karriere": KARRIERE,
                          f"{basis}/karriere/summer-analyst-2027": ANNONSE}, nede=NEDE)
    nettleser = FalskNettleser({})
    oppslag = ag.Arbeidsgiveroppslag(klient, sti=tmp_path / "k.yaml", nettleser=nettleser)
    assert oppslag.finn("Eksempel Kapital ASA", "Summer Analyst 2027", "oslo").funn is not None
    assert nettleser.aapnet == []


def test_nettleseren_respekterer_robots_og_forbudte_sider(tmp_path):
    basis = "https://www.eksempelkapital.no"
    # robots.txt forbyr lista: den åpnes verken vanlig eller i nettleseren.
    klient = FalskKlient({f"{basis}/robots.txt": "User-agent: *\nDisallow: /karriere\n",
                          f"{basis}/": FORSIDE, f"{basis}/karriere": TOM_LISTE}, nede=NEDE)
    nettleser = FalskNettleser({f"{basis}/karriere": (f"{basis}/karriere", KARRIERE)})
    oppslag = ag.Arbeidsgiveroppslag(klient, sti=tmp_path / "k.yaml", nettleser=nettleser)
    assert oppslag.finn("Eksempel Kapital ASA", "Summer Analyst 2027", "oslo").funn is None
    assert nettleser.aapnet == []
    # Siden sender nettleseren videre til LinkedIn: svaret brukes ikke.
    klient = FalskKlient({f"{basis}/": FORSIDE, f"{basis}/karriere": TOM_LISTE}, nede=NEDE)
    nettleser = FalskNettleser({f"{basis}/karriere": ("https://www.linkedin.com/company/x/jobs", KARRIERE)})
    oppslag = ag.Arbeidsgiveroppslag(klient, sti=tmp_path / "k2.yaml", nettleser=nettleser)
    assert oppslag.finn("Eksempel Kapital ASA", "Summer Analyst 2027", "oslo").funn is None


def test_maks_sider_i_nettleseren(tmp_path, monkeypatch):
    monkeypatch.setattr(ag, "MAKS_JS_SIDER", 0)
    basis = "https://www.eksempelkapital.no"
    klient = FalskKlient({f"{basis}/": FORSIDE, f"{basis}/karriere": TOM_LISTE}, nede=NEDE)
    nettleser = FalskNettleser({f"{basis}/karriere": (f"{basis}/karriere", KARRIERE)})
    oppslag = ag.Arbeidsgiveroppslag(klient, sti=tmp_path / "k.yaml", nettleser=nettleser)
    assert oppslag.finn("Eksempel Kapital ASA", "Summer Analyst 2027", "oslo").funn is None
    assert nettleser.aapnet == []


def test_falsk_klient_starter_aldri_ekte_nettleser(tmp_path):
    assert ag.Arbeidsgiveroppslag(FalskKlient({}), sti=tmp_path / "k.yaml").nettleser is None
