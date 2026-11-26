"""Datoer: lese norske, danske og engelske datoer og gjøre dem om til ISO 8601 (Europe/Oslo)."""

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time

from zoneinfo import ZoneInfo

from scraper.tekst import normaliser

OSLO = ZoneInfo("Europe/Oslo")

# Månedsnavn og forkortelser på norsk, dansk og engelsk -> månedsnummer.
MANEDER = {
    "januar": 1, "january": 1, "jan": 1,
    "februar": 2, "february": 2, "feb": 2,
    "mars": 3, "marts": 3, "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "mai": 5, "maj": 5, "may": 5,
    "juni": 6, "june": 6, "jun": 6,
    "juli": 7, "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9,
    "oktober": 10, "october": 10, "okt": 10, "oct": 10,
    "november": 11, "nov": 11,
    "desember": 12, "december": 12, "des": 12, "dec": 12,
}
# Månedsnavn til visning: MANEDSNAVN[12] == "desember".
MANEDSNAVN = ["","januar", "februar", "mars", "april", "mai", "juni", "juli",
              "august", "september", "oktober", "november", "desember"]

# Lengste navn først, så «mars» prøves før «mar».
_MANED = "|".join(sorted(MANEDER, key=len, reverse=True))

# Valgfritt klokkeslett rett etter en dato: «, kl. 12:00», «kl 12.00», « 23:59».
# (?![.:]?\d) hindrer at neste dato («14.12.2026») tolkes som klokka 14:12.
_KLOKKE = r"(?:,?\s*(?:kl\.?|klokken|at)?\s*(?P<t>\d{1,2})[:.](?P<m>\d{2})(?![.:]?\d))?"

# 26.11.26 / 26.11.2026 / 1.3.2027
_DATO_TALL = re.compile(
    rf"(?<![\d.])(?P<d>\d{{1,2}})\.(?P<mn>\d{{1,2}})\.(?P<y>\d{{4}}|\d{{2}})(?!\d){_KLOKKE}"
)
# 21. desember 2026 / 3. jan. 2027 / 15 marts 2027
_DATO_ORD = re.compile(
    rf"(?<!\d)(?P<d>\d{{1,2}})\.?\s*(?P<mo>{_MANED})(?!\w)\.?,?\s+(?P<y>\d{{4}})(?!\d){_KLOKKE}"
)
# «29. oktober kl. 12.00» uten årstall (brukes bare når vi kjenner en referansedato).
# (?!\.?,?\s+\d{4}) betyr «ikke fulgt av et årstall» – da tar _DATO_ORD den.
_DATO_UTEN_AAR = re.compile(
    rf"(?<!\d)(?P<d>\d{{1,2}})\.?\s*(?P<mo>{_MANED})(?!\w)(?!\.?,?\s+\d{{4}}){_KLOKKE}"
)
# 2026-12-21 (i løpende tekst)
_DATO_ISO = re.compile(r"(?<!\d)(?P<y>\d{4})-(?P<mn>\d{2})-(?P<d>\d{2})(?!\d)")
# «august 2027» uten dag (betyr her: siste dag i måneden)
_MANED_AAR = re.compile(rf"(?<!\w)(?P<mo>{_MANED})(?!\w)\.?\s+(?P<y>\d{{4}})(?!\d)")

_LOPENDE = re.compile(r"(?<!\w)(løpende|fortløpende|løbende|fortløbende|snarest|asap|rolling)(?!\w)")
_FRIST_ORD = re.compile(
    r"(?<!\w)(søknadsfrist|ansøgningsfrist|application deadline|deadline|frist|apply by"
    r"|søk innen|senest innen)(?!\w)"
)


@dataclass
class Frist:
    frist: str | None     # ISO 8601, eller None
    lopende: bool = False


@dataclass
class _DatoTreff:
    start: int
    slutt: int
    dato: date
    klokkeslett: time | None


def _lag_dato(aar: str, maaned: int, dag: str) -> date | None:
    """Lager en dato, eller None hvis den ikke finnes (f.eks. 31. februar)."""
    a = int(aar)
    if a < 100:          # «26» -> 2026
        a += 2000
    try:
        return date(a, maaned, int(dag))
    except ValueError:
        return None


def _lag_klokke(m: re.Match) -> time | None:
    if m.groupdict().get("t") is None:
        return None
    try:
        return time(int(m["t"]), int(m["m"]))
    except ValueError:   # f.eks. «25:00»
        return None


def _finn_dato_treff(tekst: str, referanse: date | None = None) -> list[_DatoTreff]:
    """Alle hele datoer i en (normalisert) tekst, sortert etter plassering.

    Med referanse (f.eks. publiseringsdatoen) tas også datoer uten årstall med:
    året blir referanseåret, eller året etter hvis datoen da ville vært før referansen.
    """
    treff = []
    if referanse:
        for m in _DATO_UTEN_AAR.finditer(tekst):
            d = _lag_dato(str(referanse.year), MANEDER[m["mo"]], m["d"])
            if d and d < referanse:
                d = _lag_dato(str(referanse.year + 1), MANEDER[m["mo"]], m["d"])
            if d:
                treff.append(_DatoTreff(m.start(), m.end(), d, _lag_klokke(m)))
    for m in _DATO_TALL.finditer(tekst):
        if d := _lag_dato(m["y"], int(m["mn"]), m["d"]):
            treff.append(_DatoTreff(m.start(), m.end(), d, _lag_klokke(m)))
    for m in _DATO_ORD.finditer(tekst):
        if d := _lag_dato(m["y"], MANEDER[m["mo"]], m["d"]):
            treff.append(_DatoTreff(m.start(), m.end(), d, _lag_klokke(m)))
    for m in _DATO_ISO.finditer(tekst):
        if d := _lag_dato(m["y"], int(m["mn"]), m["d"]):
            treff.append(_DatoTreff(m.start(), m.end(), d, None))
    return sorted(treff, key=lambda t: t.start)


def _til_iso(d: date, kl: time | None) -> str:
    """Bare dato -> «2026-12-21». Med klokkeslett -> «2026-12-21T12:00:00+01:00»."""
    if kl is None:
        return d.isoformat()
    return datetime.combine(d, kl, tzinfo=OSLO).isoformat(timespec="seconds")


def _fra_iso(s: str) -> str | None:
    """Leser en ISO-dato (f.eks. fra NAV-API-et). Uten tidssone antas norsk tid."""
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if len(s) == 10:                      # bare dato, «2026-12-21»
        return dt.date().isoformat()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=OSLO)
    return dt.astimezone(OSLO).isoformat(timespec="seconds")


def parse_frist(raa: str | None) -> Frist:
    """Leser et fristfelt fra en kilde, f.eks. «26.11.26», «Løpende» eller en ISO-dato."""
    if not raa or not raa.strip():
        return Frist(None)
    t = normaliser(raa)
    if _LOPENDE.search(t):
        return Frist(None, lopende=True)
    if iso := _fra_iso(raa.strip()):
        return Frist(iso)
    treff = _finn_dato_treff(t)
    if not treff:
        return Frist(None)
    return Frist(_til_iso(treff[0].dato, treff[0].klokkeslett))


def finn_frist_i_tekst(tekst: str | None, referanse: date | None = None) -> Frist:
    """Leter etter «Søknadsfrist: …» o.l. i en annonsetekst og leser datoen etter.

    referanse = publiseringsdatoen, brukes når fristen står uten årstall.
    """
    t = normaliser(tekst)
    for m in _FRIST_ORD.finditer(t):
        vindu = t[m.end(): m.end() + 80]   # de neste 80 tegnene etter ordet
        if _LOPENDE.search(vindu[:30]):
            return Frist(None, lopende=True)
        if treff := _finn_dato_treff(vindu, referanse):
            return Frist(_til_iso(treff[0].dato, treff[0].klokkeslett))
    return Frist(None)


def finn_datoer(tekst: str | None) -> list[date]:
    """Alle datoer i en tekst. «august 2027» uten dag regnes som siste dag i måneden."""
    t = normaliser(tekst)
    treff = _finn_dato_treff(t)
    datoer = [tr.dato for tr in treff]
    # Visk ut hele datoer først, så «26. februar 2027» ikke også telles som «februar 2027».
    tegn = list(t)
    for tr in treff:
        tegn[tr.start:tr.slutt] = " " * (tr.slutt - tr.start)
    for m in _MANED_AAR.finditer("".join(tegn)):
        aar, mnd = int(m["y"]), MANEDER[m["mo"]]
        siste_dag = calendar.monthrange(aar, mnd)[1]
        datoer.append(date(aar, mnd, siste_dag))
    return datoer


def frist_tidspunkt(frist: str | None) -> datetime | None:
    """Fristen som tidspunkt i norsk tid. Uten klokkeslett regnes den som kl. 23:59."""
    if not frist:
        return None
    if len(frist) == 10:
        return datetime.combine(date.fromisoformat(frist), time(23, 59), tzinfo=OSLO)
    return datetime.fromisoformat(frist).astimezone(OSLO)


def naa_oslo() -> datetime:
    return datetime.now(OSLO)


def er_utlopt(frist: str | None, naa: datetime | None = None) -> bool:
    """True hvis fristen er passert. Ingen frist = ikke utløpt."""
    tidspunkt = frist_tidspunkt(frist)
    if tidspunkt is None:
        return False
    return tidspunkt < (naa or naa_oslo())


def norsk_dato(d: date) -> str:
    """date(2027, 6, 30) -> «30. juni 2027»."""
    return f"{d.day}. {MANEDSNAVN[d.month]} {d.year}"


def vis_frist(frist: str | None) -> str:
    """«2026-12-21T12:00:00+01:00» -> «21. desember 2026, kl. 12:00». Bare dato -> uten klokkeslett."""
    tidspunkt = frist_tidspunkt(frist)
    if tidspunkt is None:
        return "Ikke oppgitt"
    if len(frist) == 10:
        return norsk_dato(tidspunkt.date())
    return f"{norsk_dato(tidspunkt.date())}, kl. {tidspunkt:%H:%M}"
