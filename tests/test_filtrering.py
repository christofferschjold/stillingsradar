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
    assert v.omrade == "Finans og investering"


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
    assert vurder(lag("Økonomiassistent", stillingstype="Praksis"), regler).med


def test_engasjement_folger_arbeidsperiode_regelen(regler):
    assert "engasjement" in {o for o, _ in regler.korttid_typer.monstre}
    v = vurder(lag("Engasjement som økonomirådgiver",
                   tekst="Engasjementet varer fra 4. januar til 30. april 2027."), regler)
    assert not v.med
    assert v.grunn == "Arbeidsperiode til 30. april 2027 (etter 28. februar 2027)"
    kort = vurder(lag("Engasjementsstilling i finans",
                      tekst="Periode: 4. januar – 26. februar 2027."), regler)
    assert kort.med and kort.sjekk_krav_grunner == []


# --- Karriereord (hovedregel) og område ---

@pytest.mark.parametrize("tittel, omrade", [
    ("Revisjonsmedarbeider – sommerjobb", "Revisjon"),
    ("Audit Intern", "Revisjon"),
    ("Sommerjobb i regnskap", "Økonomi og regnskap"),
    ("Økonomiassistent – vikariat", "Økonomi og regnskap"),
    ("Tax Intern", "Økonomi og regnskap"),
    ("Summer Internship – Private Equity", "Finans og investering"),
    ("Summer Intern M&A", "Finans og investering"),
    ("Risk Analyst Intern", "Bank og risiko"),             # Bank og risiko før Analyse
    ("Sommerjobb i Compliance", "Bank og risiko"),
    ("Business Development Intern", "Forretningsutvikling"),
    ("Summer Intern 2027 Operations", "Logistikk og innkjøp"),
    ("Innkjøpsassistent – vikariat", "Logistikk og innkjøp"),
    ("Summer Internship i BearingPoint sitt Strategy-team!", "Rådgivning og strategi"),
    ("Konsulent – vikariat", "Rådgivning og strategi"),
    ("Dataanalytiker – sommerjobb", "Analyse"),
    ("Business Analyst Intern", "Analyse"),
])
def test_karriereord_gir_omrade(regler, tittel, omrade):
    v = vurder(lag(tittel, frist="2026-12-15", tekst="Periode: januar–februar 2027."), regler)
    assert v.med, v.grunn
    assert v.omrade == omrade


def test_konsulent_er_hele_ordet(regler):
    v = vurder(lag("Vikariat som førstekonsulent"), regler)
    assert not v.med and v.grunn == "Ingen karriereord i tittelen"


def test_vanlig_jobb_uten_fagord_faller_ut(regler):
    v = vurder(lag("Sommerjobb i kundeservice"), regler)
    assert not v.med and v.grunn == "Ingen karriereord i tittelen"


def test_internship_i_relevant_bransje_slipper_gjennom(regler):
    v = vurder(lag("Summer Internship 2027", bransje="Økonomi og finans"), regler)
    assert v.med and v.omrade == "Økonomi og regnskap"
    v = vurder(lag("Visiting Associate, Internship", bransje="Consulting"), regler)
    assert v.med and v.omrade == "Rådgivning og strategi"


def test_internship_i_relevant_selskap_slipper_gjennom(regler):
    v = vurder(lag("EY søker interns til Elevate@EY | Vinter 2027", selskap="EY",
                   tekst="Som intern i Elevate@EY blir du en del av revisjonsavdelingen."), regler)
    assert v.med and v.omrade == "Revisjon"
    v = vurder(lag("Summer Internship 2027", selskap="Equinor ASA", bransje="Teknologi"), regler)
    assert v.med and v.omrade == "Energi"


def test_selskap_kommer_foran_bransje_for_omrade(regler):
    # Internship Norge bruker den grove bransjen «Økonomi og finans» for alle disse.
    for selskap, omrade in [("Boston Consulting Group", "Rådgivning og strategi"),
                            ("HitecVision", "Finans og investering"),
                            ("Ferd Digital", "Finans og investering")]:
        v = vurder(lag("Summer Internship 2027", selskap=selskap, bransje="Økonomi og finans"), regler)
        assert v.med and v.omrade == omrade, selskap


def test_logistikkselskaper_gir_ikke_unntak(regler):
    v = vurder(lag("Summer Internship 2027", selskap="Posten Bring AS", bransje="Teknologi"), regler)
    assert not v.med and v.grunn == "Internship uten relevant bransje eller selskap"


@pytest.mark.parametrize("tittel, ord_", [
    ("IT-konsulent – sommerjobb", "it-*"),
    ("IT-rådgiver vikariat", "it-*"),
    ("Sommerstudent 2027 – Subsurface Data Science", "data science"),
    ("Summer Internship 2027 - Data & AI!", "data & ai"),
    ("Summer Internship i Software Consulting", "software"),
    ("Sommerstudent geologi", "geolog*"),
    ("Machine Learning Intern", "machine learning"),
])
def test_tekniske_titler_utelukkes(regler, tittel, ord_):
    assert forfilter_tittel(tittel, regler) == f"Tittel: «{ord_}»"


def test_selskapslista_overstyrer_ikke_tekniske_titler(regler):
    for tittel, selskap in [("Sommerstudent 2027 – Subsurface Data Science", "Aker BP"),
                            ("Summer Internship 2027 - Data & AI!", "BearingPoint")]:
        assert not vurder(lag(tittel, selskap=selskap, bransje="Økonomi og finans"), regler).med


def test_internship_uten_relevant_bransje_eller_selskap_faller_ut(regler):
    v = vurder(lag("Summer Internship 2027", selskap="Tenix", bransje="Ingeniør"), regler)
    assert not v.med and v.grunn == "Internship uten relevant bransje eller selskap"


def test_unntaket_gjelder_bare_internships(regler):
    v = vurder(lag("Sommerjobb 2027", selskap="DNB", bransje="Økonomi og finans"), regler)
    assert not v.med and v.grunn == "Ingen karriereord i tittelen"


def test_omrade_aldri_fra_annonseteksten(regler):
    v = vurder(lag("Summer Internship 2027", selskap="EY",
                   tekst="Du jobber med finans, bank og strategi."), regler)
    assert v.omrade == "Revisjon"                 # fra selskapet, ikke teksten
    v = vurder(lag("Summer Internship 2027", bransje="Økonomi og finans",
                   tekst="Du jobber med strategi."), regler)
    assert v.omrade == "Økonomi og regnskap"      # fra bransjen, ikke teksten


def test_fast_stilling_fra_kilden_utelukkes(regler):
    v = vurder(lag("Regnskapsmedarbeider vikar", fast_stilling=True), regler)
    assert not v.med and v.grunn == "Fast stilling (oppgitt av kilden)"


@pytest.mark.parametrize("tittel, felt", [
    ("Tilkallingsvikar", {}),
    ("Tilkallingsvikar i Kontorfag", {}),
    ("Ekstrahjelp til New Yorker i Stovner", {"selskap": "New Yorker"}),
    ("Tilkallingsvikar søkes – renhold og trappevask i Oslo", {}),
    ("Tilkallingsvikar gaming senter", {}),
    ("Kundeservice 1 års vikariat", {}),
    ("Teamleder Digital arbeidsplass (intern IT)",
     {"stillingstype": "Praksis", "selskap": "Entur", "bransje": "Teknologi"}),
    ("Creative Designer Internship", {"stillingstype": "Sommerinternship"}),
    ("Sommervikarer til VG sport", {"stillingstype": "Sommerjobb", "selskap": "Schibsted"}),
    ("Kjøkkenassistent / Sesongkokk", {}),
    ("HR-student – deltidsjobb Organisasjonsutvikling & Kompetanse", {"stillingstype": "Deltid"}),
    ("To vikariat – Førstekonsulent/Rådgjevar", {}),
    ("Julevikar i 10% stilling til Musti Vinderen", {}),
    ("Sommerjobb 2027", {"stillingstype": "Sommerjobb", "selskap": "Implenia"}),
    ("Sommerjobb som UX-designer", {}),
    ("Vikariat Teamleder", {}),
    ("NTB søker sommervikarer til foto- og videoredaksjonen", {"selskap": "NTB"}),
])
def test_disse_titlene_faller_ut(regler, tittel, felt):
    # Teksten har en stillingstype, så det er karriereord/utelukk-reglene som avgjør.
    v = vurder(lag(tittel, tekst="Midlertidig stilling, ekstrahjelp.", **felt), regler)
    assert not v.med, f"{tittel} slapp gjennom"


# --- Sted ---

def test_ikke_oslo(regler):
    v = vurder(lag("Sommerjobb i regnskap", sted="Bergen"), regler)
    assert not v.med
    assert v.grunn == "Ikke Oslo: Bergen"


def test_mangler_sted(regler):
    v = vurder(lag("Sommerjobb i regnskap", sted=None), regler)
    assert v.med
    assert "Sted ikke oppgitt" in v.sjekk_krav_grunner


def test_usikkert_sted(regler):
    v = vurder(lag("Sommerjobb i regnskap", sted="Hele Norge"), regler)
    assert v.med
    assert v.sjekk_krav_grunner == ["Usikkert sted: Hele Norge"]


def test_oslo_og_hybrid_er_oslo(regler):
    v = vurder(lag("Sommerjobb i regnskap", sted="Oslo, hybrid"), regler)
    assert v.med and v.sjekk_krav_grunner == []


@pytest.mark.parametrize("sted", ["Skøyen", "Nydalen", "Bjørvika", "Aker Brygge",
                                  "Majorstuen", "Helsfyr", "Økern", "Vika", "Oslo - Sentrum"])
def test_oslo_bydeler_er_oslo(regler, sted):
    # parametrize kjører den samme testen én gang per sted i lista.
    v = vurder(lag("Sommerjobb i regnskap", sted=sted), regler)
    assert v.med and v.sjekk_krav_grunner == []


def test_sentrum_alene_er_ikke_oslo(regler):
    assert not vurder(lag("Sommerjobb i regnskap", sted="Bergen sentrum"), regler).med


@pytest.mark.parametrize("sted", ["Fornebu", "Lysaker", "Lysaker Brygge", "Bærum",
                                  "Sandvika", "Lillestrøm", "Asker"])
def test_naer_oslo_gir_sjekk_krav(regler, sted):
    v = vurder(lag("Sommerjobb i regnskap", sted=sted), regler)
    assert v.med and v.sjekk_krav_grunner == [f"Usikkert sted: {sted}"]


def test_sted_sjekkes_ikke_i_teksten(regler):
    v = vurder(lag("Sommerjobb i regnskap", tekst="Vi har kontorer i Bergen og jobber hybrid."), regler)
    assert v.med and v.sjekk_krav_grunner == []


# --- Utelukk ---

def test_utelukk_tittel_markedsforing(regler):
    v = vurder(lag("Markedsføringsassistent – sommerjobb"), regler)
    assert not v.med and v.grunn == "Tittel: «markedsfør*»"


def test_utelukk_tittel_wildcard(regler):
    v = vurder(lag("Sivilingeniør sommerjobb"), regler)
    assert not v.med and v.grunn == "Tittel: «*ingeniør»"


def test_utelukk_tekst(regler):
    v = vurder(lag("Sommerjobb i regnskap", tekst="Vi har krav om mastergrad."), regler)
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
    assert forfilter_tittel("Senior Controller", regler) == "Tittel: «senior*»"
    assert forfilter_tittel("Sommerjobb", regler) is None


@pytest.mark.parametrize("tittel", ["Rådgiver/seniorrådgiver mobilitet og samfunn - Vikariat",
                                    "Seniorrådgiver økonomi", "Senior Analyst", "Seniorkonsulent"])
def test_senior_utelukkes_ogsaa_i_sammensatte_ord(regler, tittel):
    assert forfilter_tittel(tittel, regler) == "Tittel: «senior*»"


def test_forfilter_karriereord(regler):
    # Uten fagord og uten internship-type forkastes annonsen før annonsesiden hentes.
    assert forfilter(lag("Tilkallingsvikar gaming senter"), regler) == "Ingen karriereord i tittelen"
    assert forfilter(lag("Summer Internship 2027"), regler) is None      # internship: avgjøres senere


def test_forfilter_sted(regler):
    assert forfilter(lag("Analytiker", sted="Trondheim"), regler) == "Ikke Oslo: Trondheim"
    assert forfilter(lag("Analytiker", sted="Hele Norge"), regler) is None   # usikker -> videre
    assert forfilter(lag("Analytiker", sted=None), regler) is None           # ukjent -> videre
    assert forfilter(lag("Senior Analyst"), regler) == "Tittel: «senior*»"


# --- Sjekk krav ---

def test_trainee_og_graduate_gir_sjekk_krav(regler):
    v = vurder(lag("Graduate Trainee – summer internship i finans"), regler)
    assert v.med
    assert "Tittel: «trainee»" in v.sjekk_krav_grunner
    assert "Tittel: «graduate»" in v.sjekk_krav_grunner


def test_sjekk_krav_i_teksten(regler):
    v = vurder(lag("Sommerjobb i regnskap", tekst="Du må ha egen bil."), regler)
    assert v.med
    assert v.sjekk_krav_grunner == ["Tekst: «egen bil»"]


def test_krav_jeg_oppfyller_gir_ikke_sjekk_krav(regler):
    tekst = ("Du må ha førerkort klasse B og levere politiattest. "
             "Stillingen innebærer skiftarbeid og helgearbeid.")
    v = vurder(lag("Sommerjobb i regnskap", tekst=tekst), regler)
    assert v.med and v.sjekk_krav_grunner == []


# --- Arbeidsperiode ---

def test_vikar_med_lang_periode_utelukkes(regler):
    a = lag("Vikar i regnskap", frist="2026-12-10",
            tekst="Søknadsfrist 10.12.2026. Vikariatet varer fra 2. januar til 30. juni 2027.")
    v = vurder(a, regler)
    assert not v.med
    assert v.grunn == "Arbeidsperiode til 30. juni 2027 (etter 28. februar 2027)"


def test_internship_utover_februar_utelukkes(regler):
    v = vurder(lag("Business Development Intern – jan–apr 2027", frist="2026-12-18"), regler)
    assert not v.med and v.grunn == "Arbeidsperiode til 30. april 2027 (etter 28. februar 2027)"


def test_internship_innen_februar_og_uten_dato_er_med(regler):
    v = vurder(lag("Audit Intern", tekst="Internship i januar og februar 2027."), regler)
    assert v.med and v.sjekk_krav_grunner == []
    v = vurder(lag("Audit Intern"), regler)                  # ingen dato: ikke «Sjekk krav»
    assert v.med and v.sjekk_krav_grunner == []


def test_sommerinternship_slipper_arbeidsperioden(regler):
    v = vurder(lag("Summer Internship i finans", tekst="Juni til august 2027."), regler)
    assert v.med


def test_tilkallingsvikar_har_ikke_lenger_unntak(regler):
    a = lag("Tilkallingsvikar i regnskap", tekst="Vikar fra 4. januar til 31. juli 2027.")
    v = vurder(a, regler)
    assert not v.med
    assert v.grunn == "Arbeidsperiode til 31. juli 2027 (etter 28. februar 2027)"


def test_vikar_med_kort_periode(regler):
    a = lag("Vikar i regnskap", frist="2026-12-10",
            tekst="Søknadsfrist 10.12.2026. Periode: 4. januar – 26. februar 2027.")
    assert vurder(a, regler).sjekk_krav_grunner == []


def test_vikar_uten_dato(regler):
    v = vurder(lag("Vikar i regnskap", tekst="Vi trenger en vikar."), regler)
    assert "Arbeidsperiode ikke oppgitt" in v.sjekk_krav_grunner


def test_frist_telles_ikke_som_arbeidsperiode(regler):
    a = lag("Vikar i regnskap", frist="2026-12-10", tekst="Søknadsfrist 10.12.2026.")
    assert "Arbeidsperiode ikke oppgitt" in vurder(a, regler).sjekk_krav_grunner


def test_sommerjobb_slipper_arbeidsperiode(regler):
    v = vurder(lag("Sommerjobb i bank 2027", tekst="Midlertidig stilling i juni og juli 2027."), regler)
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
    v = vurder(lag("Sommerjobb i regnskap"), r)
    assert "Arbeidsperiode ikke oppgitt" in v.sjekk_krav_grunner


@pytest.mark.parametrize("trinn, grunn", [
    ([5], "Bare for trinn 5"),
    ([1, 2], "Bare for trinn 1–2"),
    ([3, 4, 5], None),        # 3 og 4 er med
    ([4, 5], None),           # 4 er med
    ([], None),               # kilden oppgir ikke trinn
])
def test_mine_trinn(regler, trinn, grunn):
    v = vurder(lag("Summer Internship i revisjon", trinn=trinn), regler)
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
    assert forfilter_tittel("Process Engineering Intern", regler) == "Tittel: «engineer*»"
    assert forfilter_tittel("AI & Software Engineering Intern", regler) is not None


def test_kildemerknader_gir_sjekk_krav(regler):
    a = lag("Sommerjobb i regnskap", kildemerknader=["Sted gjettet fra byer i teksten"])
    v = vurder(a, regler)
    assert v.med and v.sjekk_krav_grunner == ["Sted gjettet fra byer i teksten"]
    assert vurder(a, regler).sjekk_krav_grunner == v.sjekk_krav_grunner   # dobles ikke


# --- Brede sommerinternships (punkt 2) ---

BRED_TEKST = ("Som sommerstudent jobber du med prosjekter innen økonomi, innkjøp og logistikk, "
              "forretningsutvikling og analyse. Noen prosjekter handler om IT.")


def test_bredt_sommerinternship_slipper_gjennom_med_sjekk_krav(regler):
    v = vurder(lag("Søk Summer Internship i BAMA!", selskap="BAMA Gruppen AS",
                   bransje="Teknologi", tekst=BRED_TEKST), regler)
    assert v.med
    assert "Bredt sommerinternship – sjekk at prosjektene passer" in v.sjekk_krav_grunner
    assert v.omrade is None                      # område aldri fra teksten


def test_rent_teknisk_sommerinternship_faller_ut(regler):
    tekst = ("Du jobber med software, maskinlæring og infrastruktur sammen med ingeniører. "
             "Noe økonomi og analyse.")
    v = vurder(lag("Summer Internship 2027", selskap="Tenix", bransje="Ingeniør", tekst=tekst), regler)
    assert not v.med and v.grunn == "Internship uten relevant bransje eller selskap"


def test_bredt_gjelder_bare_sommerinternships(regler):
    v = vurder(lag("Product and go-to-market internship", bransje="Teknologi", tekst=BRED_TEKST), regler)
    assert not v.med


def test_for_faa_fagord_i_teksten(regler):
    v = vurder(lag("Summer Internship 2027", bransje="Ingeniør", tekst="Litt økonomi og analyse."), regler)
    assert not v.med


# --- Forklaring av «Sjekk krav» (punkt 7) ---

def test_forklar_sjekk_krav(regler):
    from scraper.filtrering import forklar_sjekk_krav
    grunner = ["Usikkert sted: Asker", "Tekst: «master»", "Tekst: «bachelorgrad»",
               "Tittel: «trainee»", "Tekst: «python»", "Arbeidsperiode ikke oppgitt"]
    assert forklar_sjekk_krav(grunner, regler) == [
        "Usikkert sted: Asker",
        "Arbeidsperiode ikke oppgitt",
        "Nevner utdanningskrav eller studieår: «master», «bachelorgrad»",
        "Tittelen tyder på trainee- eller graduateprogram: «trainee»",
        "Nevner tekniske ferdigheter: «python»",
    ]


def test_sjekk_krav_grupper_leses_fra_yaml(regler):
    assert regler.sjekk_forklaring["gpa"] == "Nevner utdanningskrav eller studieår"
    assert regler.sjekk_forklaring["salg"] == "Tittelen tyder på kommunikasjon eller salg"
    assert {o for o, _ in regler.sjekk_tekst.monstre} >= {"master", "commission", "mandarin"}


# --- Alle brudd (rapporten over forkastede, punkt 3) ---

def test_alle_brudd_finner_alle_regler(regler):
    from scraper.filtrering import alle_brudd
    a = lag("Senior Sommerjobb", sted="Bergen")
    assert alle_brudd(a, regler) == ["Ikke Oslo: Bergen", "Tittel: «senior*»", "Ingen karriereord i tittelen"]


def test_alle_brudd_nesten_kvalifisert(regler):
    from scraper.filtrering import alle_brudd
    assert alle_brudd(lag("Sommerjobb i regnskap", sted="Bergen"), regler) == ["Ikke Oslo: Bergen"]
    assert alle_brudd(lag("Sommerjobb i regnskap"), regler) == []


# --- Byer ---

def test_kobenhavn_har_egne_stedsregler():
    r = last_regler(by="kobenhavn")
    assert r.bynavn == "København"
    assert vurder(lag("Audit Intern", sted="København K"), r).med
    assert vurder(lag("Audit Intern", sted="Kongens Lyngby"), r).sjekk_krav_grunner == [
        "Usikkert sted: Kongens Lyngby"]
    v = vurder(lag("Audit Intern", sted="Oslo"), r)
    assert not v.med and v.grunn == "Ikke København: Oslo"


def test_byens_fil_overstyrer_felles_regler(tmp_path):
    (tmp_path / "testby.yaml").write_text(
        "navn: Testby\nsted: {by: [testby], usikker: []}\nutelukk_tittel: [revisjon*]\n",
        encoding="utf-8")
    r = last_regler(by="testby", byer_mappe=tmp_path)
    # Byens utelukk_tittel erstatter hele den felles lista.
    assert forfilter_tittel("Revisjonsmedarbeider", r) == "Tittel: «revisjon*»"
    assert forfilter_tittel("Senior Controller", r) is None      # «senior» er ikke i byens liste
    assert r.karriereord                                          # resten er de felles reglene


def test_ukjent_by_gir_tydelig_feil():
    with pytest.raises(FileNotFoundError, match="Mangler byregler"):
        last_regler(by="atlantis")


# --- anvend ---

def test_anvend_skriver_til_annonsen(regler):
    a = lag("Graduate Trainee – summer internship i finans")
    anvend(a, vurder(a, regler))
    assert a.sjekk_krav is True
    assert a.relevans == 3 + 2                         # finans + type_bonus
    assert a.omrade == "Finans og investering"
    assert "sjekk_krav_grunner" not in a.til_dict()   # interne koder, ikke i jobs.json
    assert "sjekk_krav_forklaring" in a.til_dict()    # de lesbare grunnene er med
    assert "publisert" in a.til_dict()
