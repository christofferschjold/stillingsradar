"""Nøkkelordfiltrering: avgjør om en annonse er aktuell, ut fra config/filters.yaml.

Rekkefølgen står øverst i filters.yaml. Kort fortalt:
sted -> utelukk_tittel -> fast stilling -> utelukk_tekst -> stillingstype
-> fagområde (hovedregel, vurder_fag) -> sjekk_krav -> trinn -> arbeidsperiode -> relevans og område.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

from scraper.datoer import er_utlopt, finn_datoer, frist_tidspunkt, norsk_dato
from scraper.kategori import finn_kategori
from scraper.modell import Annonse
from scraper.tekst import Ordliste, normaliser

# Path(__file__) er denne fila; .parent.parent er prosjektmappa.
STANDARD_STI = Path(__file__).resolve().parent.parent / "config" / "filters.yaml"
# Byspesifikke regler: config/byer/<by>.yaml (navn, stedsregler og ev. overstyringer).
BYER_MAPPE = STANDARD_STI.parent / "byer"

# En liste med (områdenavn, Ordliste), i samme rekkefølge som i filters.yaml.
Grupper = list[tuple[str, Ordliste]]


@dataclass
class Regler:
    """Alle reglene fra filters.yaml (+ byens fil), ferdig gjort om til Ordlister."""
    bynavn: str                      # «Oslo» – brukes i «Ikke Oslo: Bergen»
    sted_by: Ordliste                # stedsord som betyr «i byen»
    sted_usikker: Ordliste
    utelukk_tittel: Ordliste
    tittel_unntak_ord: Ordliste      # ord i utelukk_tittel som ikke gjelder ...
    tittel_unntak_naar: Ordliste     # ... når tittelen også har et av disse
    sekretariat_ord: Ordliste        # utelukket i tittelen ...
    sekretariat_unntatt: Ordliste    # ... med mindre tittelen også har et av disse
    utelukk_tekst: Ordliste
    stillingstype: Ordliste
    stillingstype_tittel: Ordliste   # bare tittel og typefelt
    sjekk_tittel: Ordliste
    sjekk_tekst: Ordliste
    sjekk_forklaring: dict[str, str]  # ord i sjekk_krav -> forklaringen (gruppenavnet)
    internship_typer: Ordliste       # avledet fra stillingstype (for arbeidsperiode)
    korttid_typer: Ordliste          # avledet fra stillingstype (for arbeidsperiode)
    mine_trinn: set[int]
    siste_sluttdato: date | None     # None: arbeidsperiode-regelen er slått av (København)
    sommer_biter: list[str]          # internships med disse i tittel/type slipper arbeidsperiode
    karriereord: Grupper             # hovedregelen; gruppenavn = område
    svake_tittelord: Ordliste        # fagord som ikke er nok alene i tittelen («rådgiver», «analyse»)
    tittel_fraser_ok: Ordliste       # fraser som ikke skal utløse utelukk_tittel («sales & trading»)
    oppgaveord: Grupper              # tydelige fagord i arbeidsoppgavene; gruppenavn = område
    oppgaver_min_ord: int            # så mange ulike oppgaveord må til
    oppgaver_uten_tittelord: bool    # kan oppgavene alene være nok, uten fagord i tittelen?
    oppgaver_ikke_selskap: Ordliste  # bistand/NGO: der må fagordet stå i tittelen
    kjerneomrader: set[str]          # områder der selve selskapet viser fagområdet (revisjon, rådgivning …)
    bredt_kjennetegn: Ordliste       # brede sommerinternships (flere prosjekter hos samme arbeidsgiver)
    bredt_prosjektord: Ordliste
    bredt_stotteord: Ordliste
    bredt_ikke: Ordliste
    unntak_typer: Ordliste           # internship-typer som kan slippe karriereord-regelen
    unntak_omrader: set[str]         # bransjer (som område) som gir unntaket
    bransje_omrade: Grupper
    relevante_selskaper: Grupper
    type_bonus: list[tuple[int, Ordliste]]
    vekt: list[tuple[int, Ordliste]]
    epost: "EpostRegler | None" = None   # egne regler for e-postvarslene (seksjonen «epostvarsler»)


@dataclass
class EpostRegler:
    """Seksjonen «epostvarsler» i filters.yaml (se forklaringen der)."""
    utelukk_selskap: Ordliste        # humanitære organisasjoner, NGO-er og bistand
    alltid_ut_tittel: Grupper        # (faget, ordene): ut uansett
    annet_fag_tittel: Grupper        # (faget, ordene): ut når tittelen ikke også har et fagord
    fagord_tittel: Ordliste
    erfaring_tittel: Ordliste
    tekst_bare_sjekk: set[str]       # ord i utelukk_tekst som her bare gir «Sjekk krav»


def _epost_regler(e: dict | None) -> EpostRegler | None:
    if not e:
        return None
    return EpostRegler(
        utelukk_selskap=Ordliste(e["utelukk_selskap"]),
        alltid_ut_tittel=_grupper(e["alltid_ut_tittel"]),
        annet_fag_tittel=_grupper(e["annet_fag_tittel"]),
        fagord_tittel=Ordliste(e["fagord_tittel"]),
        erfaring_tittel=Ordliste(e["erfaring_tittel"]),
        tekst_bare_sjekk={str(o) for o in e["tekst_bare_sjekk"]},
    )


@dataclass
class Vurdering:
    med: bool
    grunn: str | None = None                     # hvorfor annonsen ble tatt ut
    sjekk_krav_grunner: list[str] = field(default_factory=list)
    relevans: int = 0
    omrade: str | None = None
    fag_fra: str = ""                            # hva som viste fagområdet (til filterloggen)


def med_ascii(ord_: list) -> list[str]:
    """Stedsordene pluss utgaven uten æøå: LinkedIn skriver «Bronshoj-Husum» for Brønshøj-Husum."""
    uten = str.maketrans({"æ": "ae", "ø": "o", "å": "a"})
    alle = [str(o) for o in ord_]
    return alle + [u for o in alle if (u := o.lower().translate(uten)) != o.lower()]


def _grupper(d: dict) -> Grupper:
    return [(str(navn), Ordliste(ord_)) for navn, ord_ in d.items()]


def _sjekk_ord(verdi, forklaring: dict[str, str]) -> list[str]:
    """sjekk_krav.tittel/tekst: enten en liste med ord, eller grupper {forklaring: [ord]}.

    Fyller inn forklaring[ord] = gruppenavn, og returnerer alle ordene i én liste.
    """
    if isinstance(verdi, dict):
        alle = []
        for gruppe, ord_ in verdi.items():
            for o in ord_:
                forklaring[str(o)] = str(gruppe)
                alle.append(str(o))
        return alle
    return [str(o) for o in verdi or []]


def les_config(sti: Path = STANDARD_STI, by: str = "oslo", byer_mappe: Path = BYER_MAPPE) -> dict:
    """De felles reglene, med byens fil lagt over.

    Alle nøkler i config/byer/<by>.yaml erstatter samme nøkkel i filters.yaml
    (f.eks. en egen «relevante_selskaper» for København). «navn» og «sted» må byen ha.
    """
    c = yaml.safe_load(sti.read_text(encoding="utf-8"))
    by_sti = byer_mappe / f"{by}.yaml"
    if not by_sti.exists():
        raise FileNotFoundError(f"Mangler byregler: {by_sti}")
    c.update(yaml.safe_load(by_sti.read_text(encoding="utf-8")) or {})
    return c


def last_regler(sti: Path = STANDARD_STI, by: str = "oslo", byer_mappe: Path = BYER_MAPPE) -> Regler:
    """Leser filters.yaml og byens regler og bygger Regler."""
    c = les_config(sti, by, byer_mappe)

    # Del stillingstypene i to: internship/sesong (slipper arbeidsperiode-regelen)
    # og korttid (vikariat, midlertidig, studentjobb o.l., som regelen gjelder for).
    typer_tittel = [str(o) for o in c.get("stillingstype_tittel") or []]
    typer = [str(o) for o in c["stillingstype"]] + typer_tittel
    biter = [str(b).lower() for b in c["arbeidsperiode"]["internship_biter"]]
    internship = [o for o in typer if any(b in o.lower() for b in biter)]
    korttid = [o for o in typer if o not in internship]

    sluttdato = c["arbeidsperiode"]["siste_sluttdato"]
    if isinstance(sluttdato, str):           # YAML leser 2027-02-28 som dato, men for sikkerhets skyld
        sluttdato = date.fromisoformat(sluttdato)

    rel = c["relevans"]
    forklaring: dict[str, str] = {}
    sjekk_tittel = _sjekk_ord(c["sjekk_krav"]["tittel"], forklaring)
    sjekk_tekst = _sjekk_ord(c["sjekk_krav"]["tekst"], forklaring)
    fag = c["fagkrav"]
    bredt = c["bredt_sommerinternship"]
    sekretariat = c["utelukk_tittel_med_unntak"]
    return Regler(
        bynavn=str(c["navn"]),
        sted_by=Ordliste(med_ascii(c["sted"]["by"])),
        sted_usikker=Ordliste(med_ascii(c["sted"]["usikker"])),
        utelukk_tittel=Ordliste(c["utelukk_tittel"]),
        tittel_unntak_ord=Ordliste((c.get("utelukk_tittel_unntak") or {}).get("ord")),
        tittel_unntak_naar=Ordliste((c.get("utelukk_tittel_unntak") or {}).get("naar")),
        sekretariat_ord=Ordliste(sekretariat["ord"]),
        sekretariat_unntatt=Ordliste(sekretariat["unntatt"]),
        utelukk_tekst=Ordliste(c["utelukk_tekst"]),
        stillingstype=Ordliste([o for o in typer if o not in typer_tittel]),
        stillingstype_tittel=Ordliste(typer_tittel),
        sjekk_tittel=Ordliste(sjekk_tittel),
        sjekk_tekst=Ordliste(sjekk_tekst),
        sjekk_forklaring=forklaring,
        internship_typer=Ordliste(internship),
        korttid_typer=Ordliste(korttid),
        mine_trinn={int(t) for t in c["mine_trinn"]},
        siste_sluttdato=sluttdato,
        sommer_biter=[str(b).lower() for b in c["arbeidsperiode"].get("sommer_biter") or []],
        karriereord=_grupper(c["karriereord"]),
        svake_tittelord=Ordliste(fag["svake_tittelord"]),
        tittel_fraser_ok=Ordliste(fag.get("tittel_fraser_ok")),
        oppgaveord=_grupper(fag["oppgaveord"]),
        oppgaver_min_ord=int(fag["min_ord"]),
        oppgaver_uten_tittelord=bool(fag.get("uten_tittelord", False)),
        oppgaver_ikke_selskap=Ordliste(fag.get("ikke_selskap")),
        kjerneomrader={str(o) for o in fag["kjerneomrader"]},
        bredt_kjennetegn=Ordliste(bredt["kjennetegn"]),
        bredt_prosjektord=Ordliste(bredt["prosjektord"]),
        bredt_stotteord=Ordliste(bredt["stotteord"]),
        bredt_ikke=Ordliste(bredt["ikke"]),
        unntak_typer=Ordliste(c["internship_unntak"]["typer"]),
        unntak_omrader={str(b) for b in c["internship_unntak"]["bransjer"]},
        bransje_omrade=_grupper(c["bransje_omrade"]),
        relevante_selskaper=_grupper(c["relevante_selskaper"]),
        type_bonus=[(int(v), Ordliste(o)) for v, o in rel["type_bonus"].items()],
        vekt=[(int(v), Ordliste(o)) for v, o in rel["vekt"].items()],
        epost=_epost_regler(c.get("epostvarsler")),
    )


# ---------------------------------------------------------------- Hjelpere for karriereord og område

def _forste_gruppe(grupper: Grupper, tekst: str) -> str | None:
    """Navnet på den første gruppen som har et ord i teksten (teksten må være normalisert)."""
    for navn, liste in grupper:
        if liste.forste_treff(tekst):
            return navn
    return None


def omrade_fra_tittel(tittel: str | None, r: Regler) -> str | None:
    return _forste_gruppe(r.karriereord, normaliser(tittel))


def omrade_fra_bransje(bransje: str | None, r: Regler) -> str | None:
    return _forste_gruppe(r.bransje_omrade, normaliser(bransje)) if bransje else None


def omrade_fra_selskap(selskap: str | None, r: Regler) -> str | None:
    return _forste_gruppe(r.relevante_selskaper, normaliser(selskap)) if selskap else None


def er_internship(tittel: str | None, typefelt: str | None, r: Regler) -> bool:
    return bool(r.unntak_typer.forste_treff(normaliser(f"{tittel or ''} {typefelt or ''}")))


def _uten(tekst: str, ordliste: Ordliste) -> str:
    """Teksten med alle treff i ordlista fjernet."""
    for _, monster in ordliste.monstre:
        tekst = monster.sub(" ", tekst)
    return tekst


def fagord_i_oppgavene(tekst: str | None, r: Regler) -> tuple[list[str], str | None]:
    """(ulike oppgaveord som står i annonseteksten, området med flest treff)."""
    t = normaliser(tekst)
    per_omrade = {navn: liste.treff(t) for navn, liste in r.oppgaveord}
    alle = [o for ord_ in per_omrade.values() for o in ord_]
    return alle, max(per_omrade, key=lambda navn: len(per_omrade[navn])) if alle else None


KORT_LINJE = 70          # overskrifter og listepunkter, ikke hele setninger


def prosjekt_i_faget(a: Annonse, r: Regler) -> str | None:
    """Linja som viser at et bredt sommerinternship har et prosjekt i fagområdene mine, ellers None."""
    if not any(b in normaliser(f"{a.tittel} {a.stillingstype or ''}") for b in r.sommer_biter):
        return None
    if not r.bredt_kjennetegn.forste_treff(normaliser(a.tekst)):
        return None
    funnet = []
    for linje in (a.tekst or "").splitlines():       # én linje = ett prosjekt, én fagretning eller ett avsnitt
        t = _uten(normaliser(linje), r.bredt_ikke)
        prosjekt = r.bredt_prosjektord.treff(t)
        antall, kort = len(prosjekt + r.bredt_stotteord.treff(t)), len(t) <= KORT_LINJE
        if prosjekt and (kort or antall >= 2):
            funnet.append((kort, antall, re.sub(r"^[\W\d]+", "", linje).strip()))
    # Den tydeligste linja vises i «Sjekk krav»: helst en overskrift, og flest fagord.
    return max(funnet, key=lambda f: f[:2])[2] if funnet else None


@dataclass
class Fag:
    """Svaret på «er selve stillingen innen fagområdene mine?»."""
    ok: bool
    omrade: str | None = None
    sjekk: str | None = None          # grunn til «Sjekk krav»
    begrunnelse: str = ""             # hva som ga treffet, eller hvorfor annonsen stoppes


def vurder_fag(a: Annonse, r: Regler) -> Fag:
    """HOVEDREGELEN. At noe er et internship eller en studiejobb, er ikke nok.

    1. Sterkt fagord i tittelen («revisjon», «controller», «corporate finance») -> ja.
    2. Internship hos et selskap som lever av faget (revisjon, rådgivning, finans) -> ja.
    3. Svakt fagord i tittelen («rådgiver», «analyse») eller et internship i riktig bransje
       -> bare hvis arbeidsoppgavene nevner minst `min_ord` ulike tydelige fagord.
       (København: også uten fagord i tittelen.)
    4. Bredt sommerinternship der minst ett prosjekt er i faget (prosjekt_i_faget) -> ja, «Sjekk krav».
    Ellers nei. Ved tvil skal annonsen ut.
    """
    tittel = normaliser(a.tittel)
    if omrade := _forste_gruppe(r.karriereord, _uten(tittel, r.svake_tittelord)):
        return Fag(True, omrade, begrunnelse="tittelen")

    internship = er_internship(a.tittel, a.stillingstype, r)
    fra_selskap = omrade_fra_selskap(a.selskap, r)
    if internship and fra_selskap in r.kjerneomrader:
        # «Commercial» hos et revisjonsselskap: selskapet er riktig, men avdelingen er usikker.
        fra_tittel = omrade_fra_tittel(a.tittel, r)
        sjekk = "Usikkert om avdelingen er innen fagområdet" if fra_tittel not in (None, fra_selskap) else None
        return Fag(True, fra_tittel or fra_selskap, sjekk, f"selskapet ({a.selskap})")

    if internship and (linje := prosjekt_i_faget(a, r)):
        kort = linje if len(linje) <= 60 else linje[:60].rsplit(" ", 1)[0] + " …"
        return Fag(True, "Flere fagområder", f"Bredt sommerinternship. Treffet er: «{kort}»", f"prosjekt («{kort}»)")

    svakt = r.svake_tittelord.forste_treff(tittel) if omrade_fra_tittel(a.tittel, r) else None
    riktig_bransje = internship and (
        fra_selskap or omrade_fra_bransje(a.bransje, r) in r.unntak_omrader)
    if not (svakt or riktig_bransje or r.oppgaver_uten_tittelord):
        return Fag(False, begrunnelse="Internship uten relevant bransje eller selskap" if internship
                   else "Ingen karriereord i tittelen")

    funnet, omrade = fagord_i_oppgavene(a.tekst, r)
    if len(funnet) >= r.oppgaver_min_ord and not r.oppgaver_ikke_selskap.forste_treff(normaliser(a.selskap)):
        return Fag(True, omrade, begrunnelse="oppgavene (" + ", ".join(funnet[:4]) + ")")
    if svakt or riktig_bransje or funnet:
        hva = f"«{svakt.strip('*')}» i tittelen" if svakt else "ikke i tittelen"
        return Fag(False, begrunnelse=f"Usikkert fagområde: {hva}, og oppgavene viser det ikke tydelig")
    return Fag(False, begrunnelse="Ingen fagord i tittelen eller oppgavene")


def tittel_kan_passe(tittel: str | None, typefelt: str | None, r: Regler) -> bool:
    """Kan annonsen komme gjennom karriereord-regelen? (Bare tittel og type, ingen nettkall.)

    Ja hvis tittelen har et fagord, eller annonsen er et internship (da avgjøres
    unntaket senere, når vi kjenner bransjen), eller oppgavene alene kan være nok.
    """
    return bool(r.oppgaver_uten_tittelord or omrade_fra_tittel(tittel, r) or er_internship(tittel, typefelt, r))


# ---------------------------------------------------------------- Forfilter

def forfilter_tittel(tittel: str, regler: Regler) -> str | None:
    """Grunnen hvis tittelen utelukker annonsen, ellers None."""
    t = normaliser(tittel)
    renset = _uten(t, regler.tittel_fraser_ok)
    if regler.tittel_unntak_naar.forste_treff(t):        # «student/graduate» stoppes ikke av «graduate»
        renset = _uten(renset, regler.tittel_unntak_ord)
    if ord_ := regler.utelukk_tittel.forste_treff(renset):
        return f"Tittel: «{ord_}»"
    if (ord_ := regler.sekretariat_ord.forste_treff(t)) and not regler.sekretariat_unntatt.forste_treff(t):
        return f"Tittel: «{ord_}»"
    return None


def forfilter(a: Annonse, regler: Regler) -> str | None:
    """Rask sjekk FØR vi henter annonsesiden: tittel, karriereord og sted (hvis kjent).

    Returnerer grunnen hvis annonsen kan forkastes allerede nå, ellers None.
    """
    if grunn := forfilter_tittel(a.tittel, regler):
        return grunn
    if not tittel_kan_passe(a.tittel, a.stillingstype, regler):
        return "Ingen karriereord i tittelen"
    utfall, grunn = _vurder_sted(a.sted, regler)
    return grunn if utfall == "ut" else None


def _vurder_sted(sted_raa: str | None, r: Regler) -> tuple[str, str | None]:
    """Stedsregelen. Returnerer ("ok", None), ("sjekk", grunn) eller ("ut", grunn)."""
    sted = normaliser(sted_raa)
    if not sted:
        return "sjekk", "Sted ikke oppgitt"
    if r.sted_by.forste_treff(sted):
        return "ok", None
    if r.sted_usikker.forste_treff(sted):
        return "sjekk", f"Usikkert sted: {sted_raa}"
    return "ut", f"Ikke {r.bynavn}: {sted_raa}"


# ---------------------------------------------------------------- Hele vurderingen

def vurder(a: Annonse, r: Regler) -> Vurdering:
    """Kjører alle reglene på én annonse og returnerer resultatet."""
    tittel = normaliser(a.tittel)
    typefelt = normaliser(a.stillingstype)
    tekst = normaliser(a.tekst)
    alt = f"{tittel} {typefelt} {tekst}"
    # Start med det kilden selv har merket som usikkert (list() lager en kopi).
    sjekk: list[str] = list(a.kildemerknader)

    # 1. Sted – bare stedsfeltet.
    utfall, grunn = _vurder_sted(a.sted, r)
    if utfall == "ut":
        return Vurdering(False, grunn)
    if utfall == "sjekk":
        sjekk.append(grunn)

    # 2. Utelukk på tittel.
    if grunn := forfilter_tittel(a.tittel, r):
        return Vurdering(False, grunn)

    # 2b. Kilden oppgir selv at stillingen er fast.
    if a.fast_stilling:
        return Vurdering(False, "Fast stilling (oppgitt av kilden)")

    # 3. Utelukk på hele annonsen.
    if ord_ := r.utelukk_tekst.forste_treff(f"{tittel} {tekst}"):
        return Vurdering(False, f"Tekst: «{ord_}»")

    # 4. Må være en stillingstype vi vil ha.
    if not (r.stillingstype.forste_treff(alt)
            or r.stillingstype_tittel.forste_treff(f"{tittel} {typefelt}")):
        return Vurdering(False, "Ingen aktuell stillingstype")

    # 5. Hovedregel: stillingen må være innen fagområdene mine.
    fag = vurder_fag(a, r)
    if not fag.ok:
        return Vurdering(False, fag.begrunnelse)
    if fag.sjekk:
        sjekk.append(fag.sjekk)

    # 6. Sjekk krav.
    sjekk += [f"Tittel: «{o}»" for o in r.sjekk_tittel.treff(tittel)]
    sjekk += [f"Tekst: «{o}»" for o in r.sjekk_tekst.treff(tekst)]

    # 6b. Studieår: oppgir annonsen trinn, men ingen av mine? (& er snittet av to mengder)
    if a.trinn and not (r.mine_trinn & set(a.trinn)):
        sjekk.append(f"Bare for trinn {trinn_tekst(a.trinn)}")

    # 7. Arbeidsperiode: for lang -> ut, ingen dato -> «Sjekk krav».
    utfall, grunn = _sjekk_arbeidsperiode(a, f"{tittel} {typefelt}", alt, r)
    if utfall == "ut":
        return Vurdering(False, grunn)
    if utfall == "sjekk":
        sjekk.append(grunn)

    # 8. Relevans (bare rekkefølgen ved lik frist).
    relevans = _regn_relevans(f"{tittel} {tekst}", f"{tittel} {typefelt}", r)
    return Vurdering(True, None, sjekk, relevans, fag.omrade, fag.begrunnelse)


def epost_ut(a: Annonse, r: Regler) -> str | None:
    """Grunnen hvis en e-poststilling tydelig er i et annet fag (ut fra selskap og tittel), ellers None."""
    e, tittel = r.epost, _uten(normaliser(a.tittel), r.tittel_fraser_ok)
    if o := e.utelukk_selskap.forste_treff(normaliser(a.selskap)):
        return f"Humanitær organisasjon, NGO eller bistand: «{o}»"
    for fag, liste in e.alltid_ut_tittel:
        if o := liste.forste_treff(tittel):
            return f"{fag}: «{o.strip('*')}» i tittelen"
    if o := e.erfaring_tittel.forste_treff(tittel):
        return f"Krever erfaring: «{o.strip('*')}» i tittelen"
    if not e.fagord_tittel.forste_treff(tittel):
        for fag, liste in e.annet_fag_tittel:
            if o := liste.forste_treff(tittel):
                return f"{fag}: «{o.strip('*')}» i tittelen"
    return None


def vurder_epost(a: Annonse, r: Regler) -> Vurdering:
    """Reglene for stillinger fra e-postvarslene mine (LinkedIn og FINN).

    Jeg har allerede filtrert selv i varslene, så alt er med, bortsett fra:
    - tydelig annet fag: NGO-er, ingeniør- og naturfag, IT-utvikling, jus, salg, kundeservice
      og markedsføring (epost_ut)
    - krav om fullført master eller flere års erfaring i annonseteksten (utelukk_tekst)
    Ved tvil: med, men «Sjekk krav» (f.eks. når tittelen ikke viser fagområdet).
    """
    tittel = normaliser(a.tittel)
    tekst = normaliser(a.tekst)
    sjekk: list[str] = list(a.kildemerknader)

    # Stedet er allerede sortert til riktig by. Usikre steder (Bærum, «Danmark») gir «Sjekk krav».
    utfall, grunn = _vurder_sted(a.sted, r)
    if utfall == "sjekk":
        sjekk.append(grunn)
    elif utfall == "ut":
        sjekk.append(f"Usikkert sted: {a.sted}")

    if grunn := epost_ut(a, r):
        return Vurdering(False, grunn)
    i_teksten = r.utelukk_tekst.treff(f"{tittel} {tekst}")
    if krav := [o for o in i_teksten if o not in r.epost.tekst_bare_sjekk]:
        return Vurdering(False, f"Tekst: «{krav[0]}»")

    # Område: som ellers, men uten krav. Finnes det ikke, står det «Ikke oppgitt».
    fag = vurder_fag(a, r)
    omrade = fag.omrade if fag.ok else (omrade_fra_tittel(a.tittel, r) or omrade_fra_selskap(a.selskap, r)
                                        or fagord_i_oppgavene(a.tekst, r)[1])
    fagord = r.epost.fagord_tittel.forste_treff(tittel)
    if fagord:
        hvorfor = f"Fagord i tittelen: «{fagord.strip('*')}»"
    elif fag.ok:
        hvorfor = f"Fagområdet vises av {fag.begrunnelse}"
    else:
        hvorfor = "Tvil om fagområdet, ikke tydelig annet fag"
        sjekk.append("Fagområdet er ikke tydelig i tittelen")

    # Ord som ville stoppet en vanlig kilde («kommunikation», «trainee»), nevnes i «Sjekk krav».
    if grunn := forfilter_tittel(a.tittel, r):
        sjekk.append(grunn.replace("*", ""))
    sjekk += [g for o in r.sjekk_tittel.treff(tittel) if (g := f"Tittel: «{o}»") not in sjekk]
    sjekk += [f"Tekst: «{o}»" for o in i_teksten + r.sjekk_tekst.treff(tekst)]
    relevans = _regn_relevans(f"{tittel} {tekst}", f"{tittel} {normaliser(a.stillingstype)}", r)
    return Vurdering(True, None, sjekk, relevans, omrade, hvorfor)


def _sjekk_arbeidsperiode(a: Annonse, tittel_og_type: str, alt: str,
                          r: Regler) -> tuple[str, str | None]:
    """Returnerer ("ut", grunn), ("sjekk", grunn) eller ("ok", None).

    - Sommerinternships: regelen gjelder ikke.
    - Andre internships (vinter, praksis, «jan–apr»): ut hvis de varer utover grensen.
    - Vikariat, midlertidig o.l.: ut hvis de varer utover grensen, «Sjekk krav» uten dato.
    """
    if r.siste_sluttdato is None:
        return "ok", None
    internship = bool(r.internship_typer.forste_treff(tittel_og_type))
    if internship and any(b in tittel_og_type for b in r.sommer_biter):
        return "ok", None
    if not internship and not r.korttid_typer.forste_treff(alt):
        return "ok", None
    # Søknadsfristen er ikke en del av arbeidsperioden, så den holdes utenfor.
    # Tittelen er med, fordi noen skriver perioden der («Intern – jan–apr 2027»).
    frist = frist_tidspunkt(a.frist)
    frist_dato = frist.date() if frist else None
    datoer = [d for d in finn_datoer(f"{a.tittel} {a.oppstart or ''} {a.tekst}") if d != frist_dato]
    if not datoer:
        return ("ok", None) if internship else ("sjekk", "Arbeidsperiode ikke oppgitt")
    siste = max(datoer)
    if siste > r.siste_sluttdato:
        return "ut", f"Arbeidsperiode til {norsk_dato(siste)} (etter {norsk_dato(r.siste_sluttdato)})"
    return "ok", None


def _regn_relevans(tekst: str, tittel_og_type: str, r: Regler) -> int:
    """Summen av vektene for alle ord som treffer, pluss type_bonus."""
    poeng = sum(vekt * len(liste.treff(tekst)) for vekt, liste in r.vekt)
    poeng += sum(bonus for bonus, liste in r.type_bonus if liste.forste_treff(tittel_og_type))
    return poeng


def forklar_sjekk_krav(grunner: list[str], r: Regler) -> list[str]:
    """Gjør de interne grunnene om til lesbare forklaringer for nettsiden.

    «Tekst: «master»» og «Tekst: «gpa»» -> «Nevner utdanningskrav eller studieår: «master», «gpa»».
    Andre grunner («Usikkert sted: Asker», «Arbeidsperiode ikke oppgitt») står som de er.
    """
    grupper: dict[str, list[str]] = {}       # forklaring -> ord, i den rekkefølgen de kom
    andre: list[str] = []
    for g in grunner:
        if g.startswith(("Tittel: «", "Tekst: «")):
            ord_ = g.split("«", 1)[1].rstrip("»")
            forklaring = r.sjekk_forklaring.get(ord_) or (
                "Tittelen inneholder" if g.startswith("Tittel") else "Annonsen nevner")
            liste = grupper.setdefault(forklaring, [])
            if ord_ not in liste:
                liste.append(ord_)
        elif g not in andre:
            andre.append(g)
    return andre + [f"{f}: " + ", ".join(f"«{o}»" for o in ord_) for f, ord_ in grupper.items()]


def alle_brudd(a: Annonse, r: Regler, naa=None) -> list[str]:
    """Alle reglene annonsen bryter (ikke bare den første). Brukes i rapporten over forkastede.

    En annonse som bare bryter én regel, er «nesten kvalifisert».
    Annonser som ble forkastet før annonsesiden ble hentet, har ingen tekst,
    så tekstregler kan da ikke slå til – antallet er et minimum.
    """
    tittel = normaliser(a.tittel)
    typefelt = normaliser(a.stillingstype)
    tekst = normaliser(a.tekst)
    alt = f"{tittel} {typefelt} {tekst}"
    brudd = []
    utfall, grunn = _vurder_sted(a.sted, r)
    if utfall == "ut":
        brudd.append(grunn)
    if g := forfilter_tittel(a.tittel, r):
        brudd.append(g)
    if a.fast_stilling:
        brudd.append("Fast stilling (oppgitt av kilden)")
    if o := r.utelukk_tekst.forste_treff(f"{tittel} {tekst}"):
        brudd.append(f"Tekst: «{o}»")
    if not (r.stillingstype.forste_treff(alt) or r.stillingstype_tittel.forste_treff(f"{tittel} {typefelt}")):
        brudd.append("Ingen aktuell stillingstype")
    if not (fag := vurder_fag(a, r)).ok:
        brudd.append(fag.begrunnelse)
    utfall, grunn = _sjekk_arbeidsperiode(a, f"{tittel} {typefelt}", alt, r)
    if utfall == "ut":
        brudd.append(grunn)
    if er_utlopt(a.frist, naa):
        brudd.append("Utløpt")
    return brudd


def trinn_tekst(trinn: list[int]) -> str:
    """[5] -> «5», [4, 5] -> «4–5», [3, 5] -> «3 og 5»."""
    trinn = sorted(trinn)
    if len(trinn) == 1:
        return str(trinn[0])
    if trinn == list(range(trinn[0], trinn[-1] + 1)):
        return f"{trinn[0]}–{trinn[-1]}"
    return ", ".join(map(str, trinn[:-1])) + f" og {trinn[-1]}"


def anvend(a: Annonse, v: Vurdering) -> None:
    """Skriver resultatet av vurderingen inn i annonsen."""
    a.sjekk_krav = bool(v.sjekk_krav_grunner)
    a.sjekk_krav_grunner = v.sjekk_krav_grunner
    a.relevans = v.relevans
    a.omrade = v.omrade
    a.kategori = finn_kategori(a.tittel, a.stillingstype)
