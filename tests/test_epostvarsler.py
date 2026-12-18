"""Tester for e-postvarslene (scraper/epost.py og scraper/sources/epostvarsler.py).

Eksempel-e-postene i tests/fixtures/epost/ er anonymiserte og oppdiktet (selskaper, lenker og
navn). Ingen nettkall: IMAP, NAV og arbeidsgiveroppslaget er byttet ut med falske objekter.
"""

import email
import json
from datetime import datetime
from email import policy
from pathlib import Path

import pytest

from scraper import epost
from scraper.datoer import OSLO
from scraper.filtrering import last_regler, vurder_epost
from scraper.main import kjor
from scraper.modell import Annonse
from scraper.sources import epostvarsler as ev
from scraper.sources import jobindex, nav

MAPPE = Path(__file__).parent / "fixtures" / "epost"
NAA = datetime(2026, 12, 18, 13, 0, tzinfo=OSLO)


def les_eml(navn: str) -> bytes:
    return (MAPPE / navn).read_bytes()


def melding(navn: str):
    return email.message_from_bytes(les_eml(navn), policy=policy.default)


# ---------------------------------------------------------------- Avsender og lenker

@pytest.mark.parametrize("fra, emne, forventet", [
    ("LinkedIn stillingsvarsler <jobalerts-noreply@linkedin.com>", "Stillingsvarsel", "linkedin"),
    ("LinkedIn <jobs-listings@linkedin.com>", "Nye stillinger", "linkedin"),
    ("LinkedIn <messages-noreply@linkedin.com>", "Du har en ny melding", None),
    ("FINN <agent@finn.no>", "Nye treff i lagret søk: økonomi", "finn"),
    ("FINN <FINN@inspirasjon.finn.no>", "Ukens jobbvarsler basert på din Jobbprofil", "finn"),
    ("noreply <noreply@finn.no>", "Oddvar H har gitt en vurdering", None),
    ("FINN <bedrift.jobb@finn.no>", "[Saksnummer #1]: Vi vil gjerne ha din tilbakemelding!", None),
    ("FINN <noreply@finn.no>", "Nydelig leilighet med balkong", None),
    ("Svindel <jobalerts@linkedin.com.example.no>", "Jobb", None),
    ("Noen <ola@example.com>", "Jobb i finans", None),
])
def test_avsender_type(fra, emne, forventet):
    assert epost.avsender_type(fra, emne) == forventet


def test_rens_lenker():
    assert epost.rens_linkedin("https://www.linkedin.com/comm/jobs/view/4500985044?alertAction=x&trk=y") \
        == "https://www.linkedin.com/jobs/view/4500985044"
    assert epost.rens_linkedin("https://no.linkedin.com/jobs/view/summer-analyst-at-elkem-4500985044?trk=x") \
        == "https://www.linkedin.com/jobs/view/4500985044"
    assert epost.rens_linkedin("https://www.linkedin.com/comm/jobs/alerts?trk=x") is None
    assert epost.rens_finn("https://www.finn.no/job/fulltime/ad.html?finnkode=400000001&utm=x") \
        == "https://www.finn.no/job/ad/400000001"
    assert epost.rens_finn("https://www.finn.no/job/ad/400000002?utm_source=agent") \
        == "https://www.finn.no/job/ad/400000002"
    # Sporingslenker uten synlig annonsenummer kan ikke tolkes (og åpnes ikke).
    assert epost.rens_finn("https://clicks.inspirasjon.finn.no/f/a/abc~~/AAAHahA~/xyz") is None
    assert epost.rens_finn("https://www.finn.no/lagrede-sok") is None


# ---------------------------------------------------------------- Tolking

def test_tolk_linkedin():
    s = epost.tolk_melding(melding("linkedin.eml"), "linkedin")
    assert [(x.tittel, x.selskap, x.sted, x.url) for x in s] == [
        ("Studentermedhjælper i Finance", "Eksempel Lufthavn A/S", "København, Midtjylland, Danmark",
         "https://www.linkedin.com/jobs/view/1000000001"),
        ("Student Assistant – Group Finance", "EKS | Eksempel Transport Group A/S",
         "Hvidovre kommune, Midtjylland, Danmark", "https://www.linkedin.com/jobs/view/1000000002"),
        ("Student Assistant – Marketing", "Eksempel Brands ApS", "Frederiksberg, Hovedstaden, Danmark",
         "https://www.linkedin.com/jobs/view/1000000003"),
        # Tillegget «Søk med CV og profil» etter stedet skal ikke forskyve feltene.
        ("Commercial Finance Intern", "EKSEMPEL NORDISK", "København, Midtjylland, Danmark",
         "https://www.linkedin.com/jobs/view/1000000006"),
        ("Internship at Eksempel Copenhagen", "EKS", "Midtjylland, Danmark",
         "https://www.linkedin.com/jobs/view/1000000007"),
        ("Summer Analyst 2027", "Eksempel Kapital ASA", "Oslo, Oslo, Norge",
         "https://www.linkedin.com/jobs/view/1000000004"),
        ("Studentassistent økonomi", "Eksempel Energi AS", "Bergen, Vestland, Norge",
         "https://www.linkedin.com/jobs/view/1000000005"),
    ]


def test_tolk_linkedin_med_windows_linjeskift():
    # E-post via IMAP har \r\n. Første versjon av tolkeren laget da én falsk «stilling» av bunnteksten.
    m = melding("linkedin.eml")
    tekst = next(d.get_content() for d in m.walk() if d.get_content_type() == "text/plain")
    tekst = tekst.replace("\r\n", "\n").replace("\n", "\r\n")
    s = epost.tolk_linkedin(tekst, None)
    assert [x.tittel for x in s] == ["Studentermedhjælper i Finance", "Student Assistant – Group Finance",
                                     "Student Assistant – Marketing", "Commercial Finance Intern",
                                     "Internship at Eksempel Copenhagen", "Summer Analyst 2027",
                                     "Studentassistent økonomi"]
    assert s[0].sted == "København, Midtjylland, Danmark"
    assert not any("Administrer" in (x.selskap or "") or x.tittel.endswith(".") for x in s)


def test_tolk_finn_html_og_tekst():
    m = melding("finn.eml")
    fra_html = epost.tolk_melding(m, "finn")
    assert [(x.tittel, x.selskap, x.sted, x.url) for x in fra_html] == [
        ("Økonomiassistent (deltid, student)", "Eksempel Regnskap AS", "Oslo", "https://www.finn.no/job/ad/400000001"),
        ("Sommerjobb i salg", "Eksempel Handel AS", "Oslo", "https://www.finn.no/job/ad/400000002"),
        ("Controller-vikar", "Eksempel Industri AS", "Bærum", "https://www.finn.no/job/ad/400000003"),
    ]
    # Bare ren tekst (uten HTML-del) gir de samme stillingene.
    tekst = next(d.get_content() for d in m.walk() if d.get_content_type() == "text/plain")
    fra_tekst = epost.tolk_finn(tekst, None)
    assert [(x.tittel, x.selskap, x.sted, x.url) for x in fra_tekst] == \
        [(x.tittel, x.selskap, x.sted, x.url) for x in fra_html]


def test_finn_ukesvarsel_uten_stillinger_gir_ingenting():
    html = '<p>Ukens jobbvarsler</p><a href="https://clicks.inspirasjon.finn.no/f/a/x~~/y">Oppdater jobbprofil</a>'
    assert epost.tolk_finn("Ukens jobbvarsler", html) == []


# ---------------------------------------------------------------- By

@pytest.mark.parametrize("sted, by", [
    ("København, Midtjylland, Danmark", "kobenhavn"),
    ("København Kommune, Midtjylland, Danmark", "kobenhavn"),
    ("Hvidovre kommune, Midtjylland, Danmark", "kobenhavn"),
    ("Taastrup, Midtjylland, Danmark", "kobenhavn"),
    ("Ballerup, Hovedstaden, Danmark", "kobenhavn"),
    ("Frederiksberg", "kobenhavn"),
    ("Storkøbenhavn", "kobenhavn"),
    ("Copenhagen Metropolitan Area", "kobenhavn"),
    ("Danmark", "kobenhavn"),
    ("Aarhus, Midtjylland, Danmark", None),
    ("Oslo, Oslo, Norge", "oslo"),
    ("Bærum, Akershus, Norge", "oslo"),
    ("Lysaker", "oslo"),
    ("Norge", "oslo"),
    ("Bergen, Vestland, Norge", None),
    ("Stockholm, Sverige", None),
    (None, None),
])
def test_by_for_sted(sted, by):
    assert ev.by_for_sted(sted) == by


# ---------------------------------------------------------------- IMAP (falsk)

class FalskImap:
    """Later som Gmail. Husker alle kall, så vi kan sjekke at ingenting endres."""

    def __init__(self, meldinger: list[bytes], passord_ok: bool = True):
        self.meldinger = meldinger
        self.passord_ok = passord_ok
        self.kall: list[tuple] = []

    def login(self, bruker, passord):
        self.kall.append(("login",))
        if not self.passord_ok:
            raise epost.imaplib.IMAP4.error("AUTHENTICATIONFAILED hemmelig@example.com")
        return "OK", [b"ok"]

    def list(self):
        self.kall.append(("list",))
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"',
                      b'(\\HasChildren \\Noselect) "/" "[Gmail]"',
                      b'(\\HasNoChildren) "/" "LINKEDIN / FINN"']

    def select(self, mappe, readonly=False):
        self.kall.append(("select", mappe, readonly))
        return "OK", [str(len(self.meldinger)).encode()]

    def search(self, charset, *kriterier):
        self.kall.append(("search",) + kriterier)
        return "OK", [" ".join(str(i + 1) for i in range(len(self.meldinger))).encode()]

    def fetch(self, nr, hva):
        self.kall.append(("fetch", hva))
        data = self.meldinger[int(nr) - 1]
        if "HEADER.FIELDS" in hva:
            data = data.split(b"\n\n", 1)[0] + b"\n\n"
        return "OK", [(b"1 (BODY[] {1}", data), b")"]

    def logout(self):
        self.kall.append(("logout",))


TORGET = (b"From: noreply <noreply@finn.no>\nSubject: Kristin B har gitt en vurdering\n"
          b"Message-ID: <torget@example.com>\n\nHemmelig innhold\n")


@pytest.fixture
def falsk_gmail(monkeypatch):
    imap = FalskImap([les_eml("linkedin.eml"), les_eml("finn.eml"), TORGET])
    monkeypatch.setattr(epost.imaplib, "IMAP4_SSL", lambda *a, **k: imap)
    return imap


def test_les_varsler_bare_lesetilgang(falsk_gmail):
    res = epost.les_varsler(NAA, set(), bruker="ola@example.com", passord="abcd efgh")
    assert res.lest == {"linkedin": 1, "finn": 1}
    assert res.hoppet_over == 1                            # FINN Torget leses ikke videre
    assert len(res.stillinger) == 10
    assert ("select", '"LINKEDIN / FINN"', True) in falsk_gmail.kall          # readonly
    henting = [k[1] for k in falsk_gmail.kall if k[0] == "fetch"]
    assert all("PEEK" in h for h in henting)                                # merker ikke som lest
    assert henting.count("(BODY.PEEK[])") == 2                              # Torget-e-posten åpnes ikke
    assert not {k[0] for k in falsk_gmail.kall} & {"store", "copy", "move", "expunge", "append"}
    # Bare hasher av Message-ID, aldri selve ID-en.
    assert epost.hash_id("<eksempel-linkedin-1@example.com>") in res.nye_hasher
    assert all(len(h) == 64 for h in res.nye_hasher)


def test_les_varsler_hopper_over_behandlede(falsk_gmail):
    behandlet = {epost.hash_id("<eksempel-linkedin-1@example.com>")}
    res = epost.les_varsler(NAA, behandlet, bruker="ola@example.com", passord="x")
    assert res.allerede_behandlet == 1 and res.lest == {"linkedin": 0, "finn": 1}


def test_mangler_hemmeligheter(monkeypatch):
    monkeypatch.delenv("GMAIL_USER", raising=False)
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    with pytest.raises(epost.EpostFeil, match="mangler"):
        epost.les_varsler(NAA, set())


def test_feil_passord_lekker_ikke_detaljer(monkeypatch, capsys):
    imap = FalskImap([], passord_ok=False)
    monkeypatch.setattr(epost.imaplib, "IMAP4_SSL", lambda *a, **k: imap)
    with pytest.raises(epost.EpostFeil) as feil:
        epost.les_varsler(NAA, set(), bruker="ola@example.com", passord="hemmelig-passord")
    assert "hemmelig" not in str(feil.value) and "example.com" not in str(feil.value)
    assert ("logout",) in imap.kall


def test_finn_mappe_med_norske_tegn():
    class Liste:
        def list(self):
            return "OK", [b'(\\HasNoChildren) "/" "&AMU-pne s&APg-k"', b'(\\HasNoChildren) "/" "Linkedin/Finn"']
    assert epost.finn_mappe(Liste(), "Åpne søk") == "&AMU-pne s&APg-k"
    assert epost.finn_mappe(Liste(), "LINKEDIN / FINN") == "Linkedin/Finn"
    with pytest.raises(epost.EpostFeil):
        epost.finn_mappe(Liste(), "Finnes ikke")


# ---------------------------------------------------------------- Regler for e-poststillinger

@pytest.fixture(scope="module")
def regler_oslo():
    return last_regler(by="oslo")


def vurder_tittel(tittel, regler, selskap="Eksempel AS", **felt):
    return vurder_epost(Annonse(tittel, "LinkedIn (e-postvarsel)", "u", selskap=selskap, sted="Oslo", **felt), regler)


@pytest.mark.parametrize("tittel", [
    "Finance Intern", "Student Worker Data Analyst", "Internship: Procurement Technology & Operations",
    "Student Worker, Vendor Management, Global Drug Safety", "Student til data og digitale løsninger",
    "Student Assistant, AI Adoption", "Studentassistent", "Commercial Team Intern", "HR-trainee",
    "Studentermedhjælper til analyse, kommunikation og forretningsudvikling", "Saksbehandler, deltid",
    "Forretningsudvikler, student", "Business Developer Intern", "Sales Analyst Intern", "Sales & Trading Intern",
    "Projektmedarbejder"])
def test_vurder_epost_nesten_alt_er_med(tittel, regler_oslo):
    assert vurder_tittel(tittel, regler_oslo).med


@pytest.mark.parametrize("tittel, fag", [
    ("Studiejob inden for Power Systems", "Ingeniør- og naturfag"),
    ("Quantum Computing Summer Internship", "Ingeniør- og naturfag"),
    ("Student, Lab Operations", "Ingeniør- og naturfag"),
    ("Drug Development Intern", "Ingeniør- og naturfag"),
    ("Software Engineer Intern, Finance", "IT-utvikling"),
    ("Center for Modernisering af Legacy", "IT-utvikling"),
    ("Studentudvikler", "IT-utvikling"),
    ("Legal Intern", "Jus"),
    ("Sommerjobb i salg", "Salg"),
    ("Customer Success Student", "Kundeservice"),
    ("Marketing Intern", "Markedsføring"),
    ("Senior Analyst", "Krever erfaring")])
def test_vurder_epost_tydelig_annet_fag_er_ute(tittel, fag, regler_oslo):
    v = vurder_tittel(tittel, regler_oslo)
    assert not v.med and v.grunn.startswith(fag)


def test_vurder_epost_ngo_og_krav_i_teksten(regler_oslo):
    for selskap in ("Danish Refugee Council / Dansk Flygtningehjælp", "Røde Kors"):
        assert vurder_tittel("Finance Intern", regler_oslo, selskap).grunn.startswith("Humanitær")
    v = vurder_tittel("Analyst", regler_oslo, tekst="We require at least 3 years of experience.")
    assert v.grunn == "Tekst: «at least 3 years»"
    # Full tid er ikke blant det som tar ut en e-poststilling, men det nevnes.
    v = vurder_tittel("Analyst", last_regler(by="kobenhavn"), tekst="Det er en fuldtidsstilling.")
    assert v.med and "Tekst: «fuldtidsstilling»" in v.sjekk_krav_grunner


def test_vurder_epost_uklar_tittel_gir_sjekk_krav(regler_oslo):
    assert "Fagområdet er ikke tydelig i tittelen" in vurder_tittel("Studentassistent", regler_oslo).sjekk_krav_grunner
    assert vurder_tittel("Finance Intern", regler_oslo).sjekk_krav_grunner == []


def test_vurder_epost_ved_tvil_sjekk_krav(regler_oslo):
    a = Annonse("Trainee i økonomi", "LinkedIn (e-postvarsel)", "u", sted="Bærum, Akershus, Norge")
    v = vurder_epost(a, regler_oslo)
    assert v.med
    assert "Usikkert sted: Bærum, Akershus, Norge" in v.sjekk_krav_grunner
    assert "Tittel: «trainee»" in v.sjekk_krav_grunner
    assert v.omrade                                 # «økonomi» gir område


# ---------------------------------------------------------------- Hele løpet (main.kjor)

class FalskOppslag:
    """Arbeidsgiveroppslaget uten nett: finner bare stillingen vi sier den skal finne."""

    def __init__(self, funn=None):
        self.funn = funn or {}
        self.spurt = []

    def finn(self, selskap, tittel, by):
        from scraper.arbeidsgiver import Oppslag
        self.spurt.append(selskap)
        if selskap in self.funn:
            return Oppslag(self.funn[selskap], "https://eksempel.no/karriere")
        return Oppslag(None, None)


def lag_kjoring(tmp_path, les=None, oppslag=None):
    def falsk_les(naa, behandlet):
        res = epost.Resultat()
        for navn, avs in (("linkedin.eml", "linkedin"), ("finn.eml", "finn")):
            res.lest[avs] += 1
            res.stillinger += epost.tolk_melding(melding(navn), avs)
        res.nye_hasher = ["a" * 64]
        return res
    k = ev.Kjoring(naa=NAA, sti=tmp_path / "epostvarsler.json", les=les or falsk_les)
    k.oppslag = oppslag or FalskOppslag()
    return k


def kjor_by(tmp_path, by, k):
    kilder = [ev.EpostKilde("linkedin", by, k), ev.EpostKilde("finn", by, k)]
    mappe = tmp_path / by
    mappe.mkdir(exist_ok=True)
    return kjor(kilder, NAA, jobs_sti=mappe / "jobs.json", logg_sti=mappe / "logg.json",
                cache_sti=tmp_path / "cache.json", forst_sett_sti=mappe / "forst.json", by=by)


@pytest.fixture
def uten_nav_og_jobindex(monkeypatch):
    monkeypatch.setattr(nav, "SISTE_INDEKS", {})
    monkeypatch.setattr(jobindex, "SISTE_TREFF", [])


def test_hele_lopet_oslo_og_kobenhavn(tmp_path, uten_nav_og_jobindex):
    from scraper.arbeidsgiver import Funn
    funn = Funn("https://eksempel.no/karriere/summer-analyst", "2027-01-15", False, "Juni 2027",
                "Summer Analyst 2027. Søknadsfrist 15. januar 2027.")
    k = lag_kjoring(tmp_path, oppslag=FalskOppslag({"Eksempel Kapital ASA": funn}))

    oslo = kjor_by(tmp_path, "oslo", k)
    titler = {a.tittel for a in oslo}
    assert titler == {"Summer Analyst 2027", "Økonomiassistent (deltid, student)", "Controller-vikar"}
    kapital = next(a for a in oslo if a.selskap == "Eksempel Kapital ASA")
    assert kapital.frist == "2027-01-15" and not kapital.sjekk_frist
    assert kapital.detaljer_url == "https://eksempel.no/karriere/summer-analyst"
    assert kapital.detaljer_kilde == "Arbeidsgiverens nettside"
    assert kapital.stillingstype == "Sommerinternship" and kapital.kategori == "internship"
    regnskap = next(a for a in oslo if a.selskap == "Eksempel Regnskap AS")
    assert regnskap.frist is None and regnskap.sjekk_frist and not regnskap.lopende_frist
    assert regnskap.kategori == "deltid"

    data = json.loads((tmp_path / "oslo" / "jobs.json").read_text(encoding="utf-8"))
    assert data["meta"]["kilder"] == {"LinkedIn (e-postvarsel)": "ok", "FINN (e-postvarsel)": "ok"}
    rad = next(r for r in data["annonser"] if r["selskap"] == "Eksempel Regnskap AS")
    assert rad["sjekk_frist"] is True and rad["kilde"] == "FINN (e-postvarsel)"
    nye = json.loads((tmp_path / "oslo" / "nye_oslo.json").read_text(encoding="utf-8"))
    assert {r["tittel"] for r in nye["annonser"]} == titler

    rapport = (tmp_path / "oslo" / "forkastet_oslo.md").read_text(encoding="utf-8")
    assert "## Fra e-postvarslene – fjernet (2)" in rapport
    assert "Utenfor Oslo og København: Bergen, Vestland, Norge" in rapport
    assert "Sommerjobb i salg" in rapport and "Salg: «salg» i tittelen" in rapport
    assert "## Fant ikke karriereside (2)" in rapport
    assert "- Eksempel Regnskap AS" in rapport and "- Eksempel Industri AS" in rapport

    kbh = kjor_by(tmp_path, "kobenhavn", k)
    assert {a.tittel for a in kbh} == {"Studentermedhjælper i Finance", "Student Assistant – Group Finance",
                                       "Commercial Finance Intern", "Internship at Eksempel Copenhagen"}
    rapport = (tmp_path / "kobenhavn" / "forkastet_kobenhavn.md").read_text(encoding="utf-8")
    assert "Student Assistant – Marketing" in rapport
    ef = next(a for a in kbh if a.tittel == "Internship at Eksempel Copenhagen")
    assert "Usikkert sted: Midtjylland, Danmark" in ef.sjekk_krav_forklaring
    assert "Fagområdet er ikke tydelig i tittelen" in ef.sjekk_krav_forklaring

    # Lageret: bare stillingsfelt og hasher, ingen e-postinnhold.
    k.lagre()
    lager = json.loads((tmp_path / "epostvarsler.json").read_text(encoding="utf-8"))
    assert set(lager) == {"behandlet", "stillinger"}
    assert len(lager["stillinger"]) == 10
    assert "example.com" not in json.dumps(lager)
    assert lager["stillinger"]["https://www.finn.no/job/ad/400000001"]["oppslag"] == "ingen_karriereside"


def test_ikke_slaa_opp_paa_nytt_hver_kjoring(tmp_path, uten_nav_og_jobindex):
    oppslag = FalskOppslag()
    k = lag_kjoring(tmp_path, oppslag=oppslag)
    kjor_by(tmp_path, "oslo", k)
    k.lagre()
    antall = len(oppslag.spurt)
    assert antall == 3          # én gang per stilling som kom med
    # Ny kjøring samme dag: ingen nye oppslag (prøves igjen etter NYTT_FORSOK).
    oppslag2 = FalskOppslag()
    k2 = lag_kjoring(tmp_path, oppslag=oppslag2)
    kjor_by(tmp_path, "oslo", k2)
    assert oppslag2.spurt == []


def test_uten_innlogging_hoppes_kilden_over(tmp_path, uten_nav_og_jobindex):
    # Første kjøring fyller lageret.
    k = lag_kjoring(tmp_path)
    kjor_by(tmp_path, "oslo", k)
    k.lagre()

    def feiler(naa, behandlet):
        raise epost.EpostFeil("GMAIL_USER eller GMAIL_APP_PASSWORD mangler")
    k2 = lag_kjoring(tmp_path, les=feiler)
    med = kjor_by(tmp_path, "oslo", k2)
    assert len(med) == 3                               # stillingene fra før er fortsatt med
    data = json.loads((tmp_path / "oslo" / "jobs.json").read_text(encoding="utf-8"))
    assert set(data["meta"]["kilder"].values()) == {"hoppet over"}
    assert data["meta"]["alle_kilder_ok"] is True      # ikke regnet som at kjøringen feilet


def test_samme_stilling_fra_nav_vises_en_gang(tmp_path, monkeypatch):
    # NAV-indeksen har samme stilling med litt annen tittel («Summer Analyst – 2027»).
    monkeypatch.setattr(nav, "SISTE_INDEKS", {"uuid-1": ["Summer Analyst – 2027", "Eksempel Kapital ASA"]})
    monkeypatch.setattr(jobindex, "SISTE_TREFF", [])
    monkeypatch.setattr(nav, "hent_detaljer", lambda url, klient: {
        "status": "ACTIVE", "frist": "2027-01-20", "oppstart": "juni 2027", "beskrivelse": "Om stillingen."})
    k = lag_kjoring(tmp_path)
    nav_annonse = Annonse("Summer Analyst – 2027", "NAV / arbeidsplassen.no",
                          "https://arbeidsplassen.nav.no/stillinger/stilling/uuid-1",
                          selskap="Eksempel Kapital ASA", sted="Oslo", stillingstype="Internship",
                          frist="2027-01-20", tekst="Summer internship i finans.")
    falsk_nav = type("Nav", (), {"KILDE": "NAV / arbeidsplassen.no", "hent": staticmethod(lambda kl: [nav_annonse])})
    mappe = tmp_path / "oslo"
    mappe.mkdir()
    med = kjor([falsk_nav, ev.EpostKilde("linkedin", "oslo", k), ev.EpostKilde("finn", "oslo", k)], NAA,
               jobs_sti=mappe / "jobs.json", logg_sti=mappe / "logg.json",
               cache_sti=tmp_path / "cache.json", forst_sett_sti=mappe / "forst.json", by="oslo")
    kapital = [a for a in med if a.selskap == "Eksempel Kapital ASA"]
    assert len(kapital) == 1 and kapital[0].kilde == "NAV / arbeidsplassen.no"
    assert k.statistikk["nav"] == 1
    rapport = (mappe / "forkastet_oslo.md").read_text(encoding="utf-8")
    assert "Duplikat av NAV / arbeidsplassen.no" in rapport


def test_jobindex_fra_samme_kjoring(tmp_path, monkeypatch):
    monkeypatch.setattr(nav, "SISTE_INDEKS", {})
    monkeypatch.setattr(jobindex, "SISTE_TREFF", [Annonse(
        "Studentermedhjælper i Finance", "Jobindex", "https://www.jobindex.dk/vis-job/h1",
        selskap="Eksempel Lufthavn", frist="2027-01-05", tekst="Vi søger en studentermedhjælper.")])
    k = lag_kjoring(tmp_path)
    kbh = kjor_by(tmp_path, "kobenhavn", k)
    a = next(a for a in kbh if a.tittel == "Studentermedhjælper i Finance")
    assert a.frist == "2027-01-05" and a.detaljer_kilde == "Jobindex"
    assert a.detaljer_url == "https://www.jobindex.dk/vis-job/h1"
    assert k.statistikk["jobindex"] == 1


def test_hopp_over_jobindex_beholder_forrige(tmp_path, monkeypatch):
    mappe = tmp_path / "kbh"
    mappe.mkdir()
    (mappe / "jobs.json").write_text(json.dumps({
        "sist_oppdatert": "2026-12-17T13:00:00+01:00", "meta": {"alle_kilder_ok": True, "kilder": {}},
        "annonser": [{"id": "x", "tittel": "Student Assistant Finance", "kilde": "Jobindex",
                      "url": "https://www.jobindex.dk/vis-job/1", "selskap": "Eksempel A/S",
                      "frist": "2027-01-10", "sjekk_krav": False}]}), encoding="utf-8")
    monkeypatch.setenv("HOPP_OVER", "jobindex")

    def maa_ikke_kalles(klient):
        raise AssertionError("Jobindex skulle vært hoppet over")
    monkeypatch.setattr(jobindex, "hent", maa_ikke_kalles)
    med = kjor([jobindex], NAA, jobs_sti=mappe / "jobs.json", logg_sti=mappe / "logg.json",
               cache_sti=tmp_path / "cache.json", forst_sett_sti=mappe / "forst.json", by="kobenhavn")
    assert [a.url for a in med] == ["https://www.jobindex.dk/vis-job/1"]
    data = json.loads((mappe / "jobs.json").read_text(encoding="utf-8"))
    assert data["meta"] == {"alle_kilder_ok": True, "kilder": {"Jobindex": "hoppet over"}}


def test_rydd_lageret():
    lager = {"behandlet": {"gammel": "2026-11-01", "ny": "2026-12-17"}, "stillinger": {
        "utlopt": {"sist_i_varsel": "2026-12-17T10:00:00+01:00", "detaljer": {"frist": "2026-12-01"}},
        "gyldig": {"sist_i_varsel": "2026-10-01T10:00:00+01:00", "detaljer": {"frist": "2027-01-01"}},
        "gammel": {"sist_i_varsel": "2026-11-01T10:00:00+01:00", "detaljer": None},
        "fersk": {"sist_i_varsel": "2026-12-10T10:00:00+01:00", "detaljer": None},
    }}
    ev.rydd(lager, NAA)
    assert set(lager["behandlet"]) == {"ny"}
    assert set(lager["stillinger"]) == {"gyldig", "fersk"}


def test_gjett_type():
    assert ev.gjett_type("Summer Analyst 2027") == "Sommerinternship"
    assert ev.gjett_type("Studentermedhjælper i Finance") == "Studiejobb"
    assert ev.gjett_type("Controller-vikar") == "Vikariat"
    assert ev.gjett_type("Sommerjobb i regnskap") == "Sommerjobb"
    assert ev.gjett_type("Analytiker") is None


def test_sted_uten_danske_bokstaver():
    # LinkedIn skrev «Bronshoj-Husum», og stillingen ble regnet som utenfor København.
    assert ev.by_for_sted("Bronshoj-Husum, Midtjylland, Danmark") == "kobenhavn"


def test_samme_stilling_med_selskapet_i_tittelen():
    from scraper.arbeidsgiver import samme_stilling
    assert samme_stilling("Studentermedhjælpere til Økonomienheden ved Københavns Politi", "Politi",
                          "Studentermedhjælpere til Økonomienheden", "Københavns Politi")
    assert not samme_stilling("Finance Intern - Padel", "Eksempel AS", "Finance Intern - Handball", "Eksempel AS")
    assert not samme_stilling("Finance Intern", "Eksempel AS", "Finance Intern", "Annen AS")


def test_dublett_mot_annonse_fra_forrige_kjoring(tmp_path, uten_nav_og_jobindex, monkeypatch):
    """Jobindex ble hoppet over: e-posten skal likevel ikke vises ved siden av den samme annonsen derfra."""
    from scraper.modell import Annonse as A
    monkeypatch.setenv("HOPP_OVER", "jobindex")
    sti = tmp_path / "jobs.json"
    sti.write_text(json.dumps({"annonser": [A("Studentermedhjælpere til Økonomienheden", "Jobindex", "https://j/1",
                   selskap="Københavns Politi", kategori="deltid", id="1").til_dict()]}), encoding="utf-8")

    class Epost:
        KILDE, status = "LinkedIn (e-postvarsel)", "ok"
        kjoring = type("K", (), {"uten_karriereside": set()})

        def hent(self, klient):
            return [A("Studentermedhjælpere til Økonomienheden ved Københavns Politi", self.KILDE, "https://l/1",
                      selskap="Politi", sted="København")]

        def behandle(self, a, regler, klient, cache, naa):
            return None
    med = kjor([jobindex, Epost()], NAA, jobs_sti=sti, logg_sti=tmp_path / "l.json", cache_sti=tmp_path / "c.json",
               forst_sett_sti=tmp_path / "f.json", by="kobenhavn")
    assert [a.url for a in med] == ["https://j/1"]
    assert "Duplikat av Jobindex" in (tmp_path / "forkastet_kobenhavn.md").read_text(encoding="utf-8")
