"""Nøkkelordfiltrering: avgjør om en annonse er aktuell, ut fra config/filters.yaml.

Rekkefølgen står øverst i filters.yaml. Kort fortalt:
sted -> utelukk_tittel -> utelukk_tekst -> stillingstype -> sjekk_krav
-> arbeidsperiode -> relevans (og område).
"""

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

from scraper.datoer import finn_datoer, frist_tidspunkt, norsk_dato
from scraper.modell import Annonse
from scraper.tekst import Ordliste, normaliser

# Path(__file__) er denne fila; .parent.parent er prosjektmappa.
STANDARD_STI = Path(__file__).resolve().parent.parent / "config" / "filters.yaml"

# Navn på området, ut fra hvilken vektgruppe i relevans.vekt som ga treff.
OMRADE_NAVN = {
    3: "Finans, revisjon og rådgivning",
    2: "Bank, risiko og logistikk",
    1: "Enklere stillinger",
}


@dataclass
class Regler:
    """Alle reglene fra filters.yaml, ferdig gjort om til Ordlister."""
    sted_oslo: Ordliste
    sted_usikker: Ordliste
    utelukk_tittel: Ordliste
    utelukk_tekst: Ordliste
    stillingstype: Ordliste
    stillingstype_tittel: Ordliste   # bare tittel og typefelt
    sjekk_tittel: Ordliste
    sjekk_tekst: Ordliste
    internship_typer: Ordliste    # avledet fra stillingstype
    korttid_typer: Ordliste       # avledet fra stillingstype
    mine_trinn: set[int]
    siste_sluttdato: date
    periode_bare_sjekk: Ordliste  # f.eks. tilkallingsvikar: lang periode -> bare «Sjekk krav»
    type_bonus: list[tuple[int, Ordliste]]
    vekt: list[tuple[int, Ordliste]]   # sortert med høyest vekt først


@dataclass
class Vurdering:
    med: bool
    grunn: str | None = None                     # hvorfor annonsen ble tatt ut
    sjekk_krav_grunner: list[str] = field(default_factory=list)
    relevans: int = 0
    omrade: str | None = None


def last_regler(sti: Path = STANDARD_STI) -> Regler:
    """Leser filters.yaml og bygger Regler."""
    with open(sti, encoding="utf-8") as f:
        c = yaml.safe_load(f)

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
    return Regler(
        sted_oslo=Ordliste(c["sted"]["oslo"]),
        sted_usikker=Ordliste(c["sted"]["usikker"]),
        utelukk_tittel=Ordliste(c["utelukk_tittel"]),
        utelukk_tekst=Ordliste(c["utelukk_tekst"]),
        stillingstype=Ordliste([o for o in typer if o not in typer_tittel]),
        stillingstype_tittel=Ordliste(typer_tittel),
        sjekk_tittel=Ordliste(c["sjekk_krav"]["tittel"]),
        sjekk_tekst=Ordliste(c["sjekk_krav"]["tekst"]),
        internship_typer=Ordliste(internship),
        korttid_typer=Ordliste(korttid),
        mine_trinn={int(t) for t in c["mine_trinn"]},
        siste_sluttdato=sluttdato,
        periode_bare_sjekk=Ordliste(c["arbeidsperiode"].get("bare_sjekk_krav")),
        type_bonus=[(int(v), Ordliste(o)) for v, o in rel["type_bonus"].items()],
        vekt=sorted(((int(v), Ordliste(o)) for v, o in rel["vekt"].items()),
                    key=lambda par: par[0], reverse=True),
    )


def forfilter_tittel(tittel: str, regler: Regler) -> str | None:
    """Grunnen hvis tittelen utelukker annonsen, ellers None."""
    if ord_ := regler.utelukk_tittel.forste_treff(normaliser(tittel)):
        return f"Tittel: «{ord_}»"
    return None


def forfilter(a: Annonse, regler: Regler) -> str | None:
    """Rask sjekk FØR vi henter annonsesiden: tittel, og sted hvis det er kjent fra lista.

    Returnerer grunnen hvis annonsen kan forkastes allerede nå, ellers None.
    """
    if grunn := forfilter_tittel(a.tittel, regler):
        return grunn
    utfall, grunn = _vurder_sted(a.sted, regler)
    return grunn if utfall == "ut" else None


def _vurder_sted(sted_raa: str | None, r: Regler) -> tuple[str, str | None]:
    """Stedsregelen. Returnerer ("ok", None), ("sjekk", grunn) eller ("ut", grunn)."""
    sted = normaliser(sted_raa)
    if not sted:
        return "sjekk", "Sted ikke oppgitt"
    if r.sted_oslo.forste_treff(sted):
        return "ok", None
    if r.sted_usikker.forste_treff(sted):
        return "sjekk", f"Usikkert sted: {sted_raa}"
    return "ut", f"Ikke Oslo: {sted_raa}"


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

    # 3. Utelukk på hele annonsen.
    if ord_ := r.utelukk_tekst.forste_treff(f"{tittel} {tekst}"):
        return Vurdering(False, f"Tekst: «{ord_}»")

    # 4. Må være en stillingstype vi vil ha.
    if not (r.stillingstype.forste_treff(alt)
            or r.stillingstype_tittel.forste_treff(f"{tittel} {typefelt}")):
        return Vurdering(False, "Ingen aktuell stillingstype")

    # 5. Sjekk krav.
    sjekk += [f"Tittel: «{o}»" for o in r.sjekk_tittel.treff(tittel)]
    sjekk += [f"Tekst: «{o}»" for o in r.sjekk_tekst.treff(tekst)]

    # 5b. Studieår: oppgir annonsen trinn, men ingen av mine? (& er snittet av to mengder)
    if a.trinn and not (r.mine_trinn & set(a.trinn)):
        sjekk.append(f"Bare for trinn {trinn_tekst(a.trinn)}")

    # 6. Arbeidsperiode: for lang -> ut, ingen dato -> «Sjekk krav».
    utfall, grunn = _sjekk_arbeidsperiode(a, f"{tittel} {typefelt}", alt, r)
    if utfall == "ut":
        return Vurdering(False, grunn)
    if utfall == "sjekk":
        sjekk.append(grunn)

    # 7. Relevans og område.
    relevans, omrade = _regn_relevans(f"{tittel} {tekst}", f"{tittel} {typefelt}", r)
    return Vurdering(True, None, sjekk, relevans, omrade)


def _sjekk_arbeidsperiode(a: Annonse, tittel_og_type: str, alt: str,
                          r: Regler) -> tuple[str, str | None]:
    """Vikariat/midlertidig (ikke internship).

    Returnerer ("ut", grunn) når sluttdatoen er etter grensen, ("sjekk", grunn)
    når ingen dato er oppgitt, og ("ok", None) ellers.
    """
    if r.internship_typer.forste_treff(tittel_og_type):
        return "ok", None                # sommer-/vinterinternship o.l.: regelen gjelder ikke
    if not r.korttid_typer.forste_treff(alt):
        return "ok", None
    # Søknadsfristen er ikke en del av arbeidsperioden, så den holdes utenfor.
    frist = frist_tidspunkt(a.frist)
    frist_dato = frist.date() if frist else None
    datoer = [d for d in finn_datoer(f"{a.oppstart or ''} {a.tekst}") if d != frist_dato]
    if not datoer:
        return "sjekk", "Arbeidsperiode ikke oppgitt"
    siste = max(datoer)
    if siste > r.siste_sluttdato:
        grunn = f"Arbeidsperiode til {norsk_dato(siste)} (etter {norsk_dato(r.siste_sluttdato)})"
        # Tilkallingsvikar o.l.: jeg velger selv når jeg jobber -> bare «Sjekk krav».
        if ord_ := r.periode_bare_sjekk.forste_treff(tittel_og_type):
            return "sjekk", f"{grunn}, men «{ord_.rstrip('*')}»"
        return "ut", grunn
    return "ok", None


def _regn_relevans(tekst: str, tittel_og_type: str, r: Regler) -> tuple[int, str | None]:
    """Summen av vektene for alle ord som treffer, pluss type_bonus. Område = høyeste gruppe med treff."""
    poeng = 0
    omrade = None
    for vekt, liste in r.vekt:
        treff = liste.treff(tekst)
        poeng += vekt * len(treff)
        if treff and omrade is None:
            omrade = OMRADE_NAVN.get(vekt)
    for bonus, liste in r.type_bonus:
        if liste.forste_treff(tittel_og_type):
            poeng += bonus
    return poeng, omrade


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
