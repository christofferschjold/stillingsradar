"""Tester for scraper/filtrering.py, med den ekte config/filters.yaml."""

import pytest

from scraper.filtrering import anvend, forfilter, forfilter_tittel, last_regler, trinn_tekst, vurder
from scraper.modell import Annonse


# Et «fixture» lager noe testene kan dele. scope="module": filters.yaml leses én gang.
@pytest.fixture(scope="module")
def regler():
    return last_regler()


def lag(tittel, sted="Oslo", **felt) -> Annonse:
    """Lager en testannonse med fornuftige standardverdier."""
    return Annonse(tittel=tittel, kilde="Test", url="https://example.com", sted=sted, **felt)


# --- Med, med riktig relevans og område ---

def test_sommerinternship_finans(regler):
    a = lag("Summer Internship – Finance", stillingstype="Sommerinternship",
            tekst="Du får jobbe med valuation og M&A.")
    v = vurder(a, regler)
    assert v.med
    assert v.sjekk_krav_grunner == []
    # finance + valuation + m&a = 3 × 3, pluss type_bonus 2
    assert v.relevans == 11
    assert v.omrade == "Finans, revisjon og rådgivning"


def test_winternship_i_typefeltet(regler):
    v = vurder(lag("Analyst", stillingstype="Winternship"), regler)
    assert v.med
    assert v.relevans == 3 + 2       # analyst + type_bonus


def test_praksis_far_type_bonus(regler):
    v = vurder(lag("Praksis i regnskap"), regler)
    assert v.med
    assert v.relevans == 3 + 2       # regnskap* + type_bonus


def test_praksis_bare_i_tittel_og_typefelt(regler):
    # «i praksis» i teksten gjør ikke en vanlig deltidsjobb til en praksisplass.
    v = vurder(lag("Økonomi- og driftsmedarbeider",
                   tekst="Vi er opptatt av hva du har fått til i praksis."), regler)
    assert not v.med and v.grunn == "Ingen aktuell stillingstype"
    assert vurder(lag("QHSE", stillingstype="Praksis"), regler).med


def test_engasjement_folger_arbeidsperiode_regelen(regler):
    assert "engasjement" in {o for o, _ in regler.korttid_typer.monstre}
    v = vurder(lag("Engasjement som saksbehandler",
                   tekst="Engasjementet varer fra 4. januar til 30. april 2027."), regler)
    assert not v.med
    assert v.grunn == "Arbeidsperiode til 30. april 2027 (etter 28. februar 2027)"
    kort = vurder(lag("Engasjementsstilling", tekst="Periode: 4. januar – 26. februar 2027."), regler)
    assert kort.med and kort.sjekk_krav_grunner == []


def test_enklere_stilling(regler):
    v = vurder(lag("Sommerjobb i kundeservice"), regler)
    assert v.med
    assert v.omrade == "Enklere stillinger"


def test_ingen_relevansord_gir_intet_omrade(regler):
    v = vurder(lag("Sommerjobb"), regler)
    assert v.med and v.relevans == 0 and v.omrade is None


# --- Sted ---

def test_ikke_oslo(regler):
    v = vurder(lag("Sommerjobb", sted="Bergen"), regler)
    assert not v.med
    assert v.grunn == "Ikke Oslo: Bergen"


def test_mangler_sted(regler):
    v = vurder(lag("Sommerjobb", sted=None), regler)
    assert v.med
    assert "Sted ikke oppgitt" in v.sjekk_krav_grunner


def test_usikkert_sted(regler):
    v = vurder(lag("Sommerjobb", sted="Hele Norge"), regler)
    assert v.med
    assert v.sjekk_krav_grunner == ["Usikkert sted: Hele Norge"]


def test_oslo_og_hybrid_er_oslo(regler):
    v = vurder(lag("Sommerjobb", sted="Oslo, hybrid"), regler)
    assert v.med and v.sjekk_krav_grunner == []


@pytest.mark.parametrize("sted", ["Skøyen", "Nydalen", "Bjørvika", "Aker Brygge",
                                  "Majorstuen", "Helsfyr", "Økern", "Vika", "Oslo - Sentrum"])
def test_oslo_bydeler_er_oslo(regler, sted):
    # parametrize kjører den samme testen én gang per sted i lista.
    v = vurder(lag("Sommerjobb", sted=sted), regler)
    assert v.med and v.sjekk_krav_grunner == []


def test_sentrum_alene_er_ikke_oslo(regler):
    assert not vurder(lag("Sommerjobb", sted="Bergen sentrum"), regler).med


@pytest.mark.parametrize("sted", ["Fornebu", "Lysaker", "Lysaker Brygge", "Bærum",
                                  "Sandvika", "Lillestrøm", "Asker"])
def test_naer_oslo_gir_sjekk_krav(regler, sted):
    v = vurder(lag("Sommerjobb", sted=sted), regler)
    assert v.med and v.sjekk_krav_grunner == [f"Usikkert sted: {sted}"]


def test_sted_sjekkes_ikke_i_teksten(regler):
    v = vurder(lag("Sommerjobb", tekst="Vi har kontorer i Bergen og jobber hybrid."), regler)
    assert v.med and v.sjekk_krav_grunner == []


# --- Utelukk ---

def test_utelukk_tittel_markedsforing(regler):
    v = vurder(lag("Markedsføringsassistent – sommerjobb"), regler)
    assert not v.med and v.grunn == "Tittel: «markedsfør*»"


def test_utelukk_tittel_wildcard(regler):
    v = vurder(lag("Sivilingeniør sommerjobb"), regler)
    assert not v.med and v.grunn == "Tittel: «*ingeniør»"


def test_utelukk_tekst(regler):
    v = vurder(lag("Sommerjobb", tekst="Vi har krav om mastergrad."), regler)
    assert not v.med and v.grunn == "Tekst: «krav om mastergrad»"


def test_utelukk_tekst_typografisk_apostrof(regler):
    v = vurder(lag("Summer Internship", tekst="A master’s degree is required."), regler)
    assert not v.med and v.grunn == "Tekst: «master's degree is required»"


@pytest.mark.parametrize("tittel, ord_", [
    ("Jordmor Barselavdeling Oslo - Sommervikariat", "jordmor"),
    ("Sykepleierstudenter ønskes som tilkallingsvikarer", "sykepleier*"),
    ("Er du 3. års barnevern-, vernepleie- eller sosionomstudent?", "vernepleie*"),
    ("Barnehagelærer- Vikariat", "barnehagelærer*"),
    ("Pedagogisk leder - 60% vikariat", "pedagogisk leder"),
    ("Ergoterapeut 1 Vikariat", "ergoterapeut*"),
    ("Fysioterapeut 1- Vikariater", "fysioterapeut*"),
    ("Bioingeniører til spennende vikaroppdrag", "bioingeniør*"),
    ("Tannhelsesekretær Vikariat", "*helsesekretær*"),
    ("Fastlegevikariater i Innlandet", "fastlege*"),
    ("Tannlegevikar", "tannlege*"),
    ("Barne- og ungdomspsykiater søkes til vikariater", "*psykiater*"),
    ("Psykologspesialist vikariat", "psykolog*"),
    ("2 sosionomvikariater", "sosionom*"),
    ("Sosialkonsulent - vikariat", "sosialkonsulent*"),
    ("Vikariat som helserettsjurist", "*jurist"),
    ("Vikar for sokneprest", "*prest"),
])
def test_helse_og_fagstillinger_utelukkes(regler, tittel, ord_):
    assert forfilter_tittel(tittel, regler) == f"Tittel: «{ord_}»"


@pytest.mark.parametrize("tittel", [
    "Lærervikariat - Lindeberg skole",
    "Vikariat. Stilling som assistent i Holmenkollen",
    "Renholdsmedarbeider (tilkallingsvikar) søkes til Oslo",
    "Vikariat som pedagogisk medhjelper",
    "Miljøarbeider/skoleassistent - vikariat",
    "Tilkallingsvikar til Realfag",
])
def test_lærervikar_assistent_og_renhold_utelukkes_ikke(regler, tittel):
    assert forfilter_tittel(tittel, regler) is None


def test_ingen_stillingstype(regler):
    v = vurder(lag("Butikkmedarbeider"), regler)
    assert not v.med and v.grunn == "Ingen aktuell stillingstype"


def test_forfilter_tittel(regler):
    assert forfilter_tittel("Senior Controller", regler) == "Tittel: «senior»"
    assert forfilter_tittel("Sommerjobb", regler) is None


def test_forfilter_sted(regler):
    assert forfilter(lag("Analytiker", sted="Trondheim"), regler) == "Ikke Oslo: Trondheim"
    assert forfilter(lag("Analytiker", sted="Hele Norge"), regler) is None   # usikker -> videre
    assert forfilter(lag("Analytiker", sted=None), regler) is None           # ukjent -> videre
    assert forfilter(lag("Senior Analyst"), regler) == "Tittel: «senior»"


# --- Sjekk krav ---

def test_trainee_og_graduate_gir_sjekk_krav(regler):
    v = vurder(lag("Graduate Trainee – summer internship"), regler)
    assert v.med
    assert "Tittel: «trainee»" in v.sjekk_krav_grunner
    assert "Tittel: «graduate»" in v.sjekk_krav_grunner


def test_sjekk_krav_i_teksten(regler):
    v = vurder(lag("Sommerjobb", tekst="Du må ha egen bil."), regler)
    assert v.med
    assert v.sjekk_krav_grunner == ["Tekst: «egen bil»"]


def test_krav_jeg_oppfyller_gir_ikke_sjekk_krav(regler):
    tekst = ("Du må ha førerkort klasse B og levere politiattest. "
             "Stillingen innebærer skiftarbeid og helgearbeid.")
    v = vurder(lag("Sommerjobb", tekst=tekst), regler)
    assert v.med and v.sjekk_krav_grunner == []


# --- Arbeidsperiode ---

def test_vikar_med_lang_periode_utelukkes(regler):
    a = lag("Vikar i kundeservice", frist="2026-12-10",
            tekst="Søknadsfrist 10.12.2026. Vikariatet varer fra 2. januar til 30. juni 2027.")
    v = vurder(a, regler)
    assert not v.med
    assert v.grunn == "Arbeidsperiode til 30. juni 2027 (etter 28. februar 2027)"


@pytest.mark.parametrize("tittel, ord_", [
    ("Tilkallingsvikarer Linderud skole", "tilkallingsvikar"),
    ("Ringevikar skole og AKS", "ringevikar"),
])
def test_tilkallingsvikar_lang_periode_gir_bare_sjekk_krav(regler, tittel, ord_):
    a = lag(tittel, tekst="Vikar fra 4. januar til 31. juli 2027.")
    v = vurder(a, regler)
    assert v.med
    assert (f"Arbeidsperiode til 31. juli 2027 (etter 28. februar 2027), men «{ord_}»"
            in v.sjekk_krav_grunner)


def test_vikar_med_kort_periode(regler):
    a = lag("Vikar i kundeservice", frist="2026-12-10",
            tekst="Søknadsfrist 10.12.2026. Periode: 4. januar – 26. februar 2027.")
    assert vurder(a, regler).sjekk_krav_grunner == []


def test_vikar_uten_dato(regler):
    v = vurder(lag("Vikar i kundeservice", tekst="Vi trenger en vikar."), regler)
    assert "Arbeidsperiode ikke oppgitt" in v.sjekk_krav_grunner


def test_frist_telles_ikke_som_arbeidsperiode(regler):
    a = lag("Vikar i kundeservice", frist="2026-12-10", tekst="Søknadsfrist 10.12.2026.")
    assert "Arbeidsperiode ikke oppgitt" in vurder(a, regler).sjekk_krav_grunner


def test_sommerjobb_slipper_arbeidsperiode(regler):
    v = vurder(lag("Sommerjobb 2027", tekst="Midlertidig stilling i juni og juli 2027."), regler)
    assert v.med and v.sjekk_krav_grunner == []


def test_internship_biter_leses_fra_filters_yaml(regler):
    internship = {o for o, _ in regler.internship_typer.monstre}
    korttid = {o for o, _ in regler.korttid_typer.monstre}
    assert {"winternship", "praksis", "sommerjobb", "internship"} <= internship
    assert {"vikar", "midlertidig", "studentjobb", "seasonal"} <= korttid
    assert not internship & korttid           # ingen type er i begge


def test_internship_biter_kan_endres_i_yaml(tmp_path):
    # Lag en kopi av filters.yaml der «sommer» er fjernet fra internship_biter.
    import yaml
    from scraper.filtrering import STANDARD_STI
    c = yaml.safe_load(STANDARD_STI.read_text(encoding="utf-8"))
    c["arbeidsperiode"]["internship_biter"].remove("sommer")
    kopi = tmp_path / "filters.yaml"
    kopi.write_text(yaml.safe_dump(c, allow_unicode=True), encoding="utf-8")

    r = last_regler(kopi)
    # Nå er «sommerjobb» en korttidstype, så en sommerjobb uten datoer får «Sjekk krav».
    v = vurder(lag("Sommerjobb"), r)
    assert "Arbeidsperiode ikke oppgitt" in v.sjekk_krav_grunner


@pytest.mark.parametrize("trinn, grunn", [
    ([5], "Bare for trinn 5"),
    ([1, 2], "Bare for trinn 1–2"),
    ([3, 4, 5], None),        # 3 og 4 er med
    ([4, 5], None),           # 4 er med
    ([], None),               # kilden oppgir ikke trinn
])
def test_mine_trinn(regler, trinn, grunn):
    v = vurder(lag("Summer Internship", trinn=trinn), regler)
    assert v.med                                   # trinn utelukker aldri
    assert v.sjekk_krav_grunner == ([grunn] if grunn else [])


def test_mine_trinn_leses_fra_yaml(regler):
    assert regler.mine_trinn == {3, 4}


@pytest.mark.parametrize("trinn, tekst", [
    ([5], "5"), ([4, 5], "4–5"), ([3, 4, 5], "3–5"), ([3, 5], "3 og 5"), ([1, 3, 5], "1, 3 og 5"),
])
def test_trinn_tekst(trinn, tekst):
    assert trinn_tekst(trinn) == tekst


def test_engineering_utelukkes(regler):
    assert forfilter_tittel("AI & Software Engineering Intern", regler) == "Tittel: «engineer*»"


def test_kildemerknader_gir_sjekk_krav(regler):
    a = lag("Sommerjobb", kildemerknader=["Sted gjettet fra byer i teksten"])
    v = vurder(a, regler)
    assert v.med and v.sjekk_krav_grunner == ["Sted gjettet fra byer i teksten"]
    assert vurder(a, regler).sjekk_krav_grunner == v.sjekk_krav_grunner   # dobles ikke


# --- anvend ---

def test_anvend_skriver_til_annonsen(regler):
    a = lag("Graduate Trainee – summer internship")
    anvend(a, vurder(a, regler))
    assert a.sjekk_krav is True
    assert a.relevans == 2
    assert "sjekk_krav_grunner" not in a.til_dict()   # internt felt, ikke i jobs.json
