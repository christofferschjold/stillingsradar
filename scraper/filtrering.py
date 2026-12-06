"""Nøkkelordfiltrering: avgjør om en annonse er aktuell, ut fra config/filters.yaml.

Rekkefølgen står øverst i filters.yaml. Kort fortalt:
sted -> utelukk_tittel -> fast stilling -> utelukk_tekst -> stillingstype
-> karriereord (hovedregel) -> sjekk_krav -> trinn -> arbeidsperiode -> relevans og område.
"""

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

from scraper.datoer import er_utlopt, finn_datoer, frist_tidspunkt, norsk_dato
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
    utelukk_tekst: Ordliste
    stillingstype: Ordliste
    stillingstype_tittel: Ordliste   # bare tittel og typefelt
    sjekk_tittel: Ordliste
    sjekk_tekst: Ordliste
    sjekk_forklaring: dict[str, str]  # ord i sjekk_krav -> forklaringen (gruppenavnet)
    internship_typer: Ordliste       # avledet fra stillingstype (for arbeidsperiode)
    korttid_typer: Ordliste          # avledet fra stillingstype (for arbeidsperiode)
    mine_trinn: set[int]
    siste_sluttdato: date
    sommer_biter: list[str]          # internships med disse i tittel/type slipper arbeidsperiode
    karriereord: Grupper             # hovedregelen; gruppenavn = område
    unntak_typer: Ordliste           # internship-typer som kan slippe karriereord-regelen
    unntak_omrader: set[str]         # bransjer (som område) som gir unntaket
    bransje_omrade: Grupper
    relevante_selskaper: Grupper
    bredt_min_fagord: int            # brede sommerinternships: minst så mange ulike fagord i teksten
    bredt_tekniske_ord: Ordliste     # ... og flere fagord enn tekniske ord
    type_bonus: list[tuple[int, Ordliste]]
    vekt: list[tuple[int, Ordliste]]


@dataclass
class Vurdering:
    med: bool
    grunn: str | None = None                     # hvorfor annonsen ble tatt ut
    sjekk_krav_grunner: list[str] = field(default_factory=list)
    relevans: int = 0
    omrade: str | None = None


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
    bredt = c["internship_unntak"].get("bredt_sommerinternship") or {}
    return Regler(
        bynavn=str(c["navn"]),
        sted_by=Ordliste(c["sted"]["by"]),
        sted_usikker=Ordliste(c["sted"]["usikker"]),
        utelukk_tittel=Ordliste(c["utelukk_tittel"]),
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
        unntak_typer=Ordliste(c["internship_unntak"]["typer"]),
        unntak_omrader={str(b) for b in c["internship_unntak"]["bransjer"]},
        bransje_omrade=_grupper(c["bransje_omrade"]),
        relevante_selskaper=_grupper(c["relevante_selskaper"]),
        bredt_min_fagord=int(bredt.get("min_fagord", 0)),
        bredt_tekniske_ord=Ordliste(bredt.get("tekniske_ord")),
        type_bonus=[(int(v), Ordliste(o)) for v, o in rel["type_bonus"].items()],
        vekt=[(int(v), Ordliste(o)) for v, o in rel["vekt"].items()],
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


BREDT_GRUNN = "Bredt sommerinternship – sjekk at prosjektene passer"


def fagord_i_tekst(tekst: str | None, r: Regler) -> list[str]:
    """Ulike fagord (fra karriereord) som faktisk står i teksten.

    Teller ordene i teksten, ikke mønstrene: «analyse» treffer både «analyse*» og
    «*analyse», men er bare ett fagord.
    """
    t = normaliser(tekst)
    funnet = set()
    for _, liste in r.karriereord:
        for _, monster in liste.monstre:
            funnet.update(m.group(0) for m in monster.finditer(t))
    return sorted(funnet)


def er_bredt_sommerinternship(a: Annonse, r: Regler) -> bool:
    """Sommerinternship med prosjekter i mange fag: nok fagord, og flere fagord enn tekniske ord."""
    tittel_og_type = normaliser(f"{a.tittel} {a.stillingstype or ''}")
    if not r.bredt_min_fagord or not any(b in tittel_og_type for b in r.sommer_biter):
        return False
    fag = fagord_i_tekst(a.tekst, r)
    tekniske = r.bredt_tekniske_ord.treff(normaliser(a.tekst))
    return len(fag) >= r.bredt_min_fagord and len(fag) > len(tekniske)


def tittel_kan_passe(tittel: str | None, typefelt: str | None, r: Regler) -> bool:
    """Kan annonsen komme gjennom karriereord-regelen? (Bare tittel og type, ingen nettkall.)

    Ja hvis tittelen har et fagord, eller annonsen er et internship (da avgjøres
    unntaket senere, når vi kjenner bransjen).
    """
    return bool(omrade_fra_tittel(tittel, r) or er_internship(tittel, typefelt, r))


# ---------------------------------------------------------------- Forfilter

def forfilter_tittel(tittel: str, regler: Regler) -> str | None:
    """Grunnen hvis tittelen utelukker annonsen, ellers None."""
    if ord_ := regler.utelukk_tittel.forste_treff(normaliser(tittel)):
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

    # 5. Hovedregel: fagord i tittelen. Unntak for internships i relevant bransje eller selskap.
    fra_tittel = omrade_fra_tittel(a.tittel, r)
    fra_bransje = omrade_fra_bransje(a.bransje, r)
    fra_selskap = omrade_fra_selskap(a.selskap, r)
    if not fra_tittel:
        if not er_internship(a.tittel, a.stillingstype, r):
            return Vurdering(False, "Ingen karriereord i tittelen")
        if fra_bransje not in r.unntak_omrader and not fra_selskap:
            if not er_bredt_sommerinternship(a, r):
                return Vurdering(False, "Internship uten relevant bransje eller selskap")
            sjekk.append(BREDT_GRUNN)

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

    # 8. Relevans (rekkefølge ved lik frist) og område (tittel -> selskap -> bransje).
    #    Selskapet kommer før bransjen fordi noen kilder har grove bransjer
    #    («Økonomi og finans» for både BCG og HitecVision).
    relevans = _regn_relevans(f"{tittel} {tekst}", f"{tittel} {typefelt}", r)
    return Vurdering(True, None, sjekk, relevans, fra_tittel or fra_selskap or fra_bransje)


def _sjekk_arbeidsperiode(a: Annonse, tittel_og_type: str, alt: str,
                          r: Regler) -> tuple[str, str | None]:
    """Returnerer ("ut", grunn), ("sjekk", grunn) eller ("ok", None).

    - Sommerinternships: regelen gjelder ikke.
    - Andre internships (vinter, praksis, «jan–apr»): ut hvis de varer utover grensen.
    - Vikariat, midlertidig o.l.: ut hvis de varer utover grensen, «Sjekk krav» uten dato.
    """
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
    if not omrade_fra_tittel(a.tittel, r):
        if not er_internship(a.tittel, a.stillingstype, r):
            brudd.append("Ingen karriereord i tittelen")
        elif (omrade_fra_bransje(a.bransje, r) not in r.unntak_omrader
              and not omrade_fra_selskap(a.selskap, r) and not er_bredt_sommerinternship(a, r)):
            brudd.append("Internship uten relevant bransje eller selskap")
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
