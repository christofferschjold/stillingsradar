"""Felles hjelpefunksjoner for å tolke annonsetekst, brukt av flere kilder."""

import re

from scraper.datoer import MANEDER
from scraper.tekst import normaliser

_MANED = "|".join(sorted(MANEDER, key=len, reverse=True))

# «Oppstart er januar 2027», «Oppstart: 4. januar 2027», «oppstart 01.01.2027»
_OPPSTART = re.compile(
    rf"(?<!\w)oppstart\w*\s*(?:er|blir|i|:)?\s*:?\s*"
    rf"((?:\d{{1,2}}\.\s*)?(?:{_MANED})\w*\s+\d{{4}}|\d{{1,2}}\.\d{{1,2}}\.\d{{2,4}})",
    re.IGNORECASE,
)
# «Summer Internship 2027» / «Vinter 2027» i tittelen
_SESONG = re.compile(r"(?<!\w)(sommer|summer|vinter|winter)\D{0,30}?(20\d\d)", re.IGNORECASE)


# «Internship» som stillingstype: internship, summer intern, sommerintern eller «intern» som eget ord.
_INTERNSHIP = re.compile(
    r"(?<!\w)internships?(?!\w)|summer\s+interns?(?!\w)|sommerintern\w*|(?<!\w)interns?(?!\w)")
# … men ikke «intern» som betyr «innad i selskapet» (intern revisjon, intern IT o.l.).
# Sammensatte ord som internrevisor, internkontroll og internasjonal treffer aldri,
# fordi «intern» der ikke står som eget ord.
_IKKE_INTERNSHIP = re.compile(
    r"(?<!\w)intern\s+(revisjon|revisor|kontroll|it|kommunikasjon|rådgiver|rekruttering)(?!\w)")


def er_internship_tittel(tittel: str | None) -> bool:
    """Sier tittelen at dette er et internship? (Se reglene over.)"""
    t = normaliser(tittel)
    renset = _IKKE_INTERNSHIP.sub(" ", t)
    return bool(_INTERNSHIP.search(renset))


def iso_dato(verdi: str | None) -> str | None:
    """«2026-11-20T00:56:47+01:00» eller «2026-11-21» -> «2026-11-21». Ugyldig -> None."""
    if verdi and re.match(r"\d{4}-\d{2}-\d{2}", verdi):
        return verdi[:10]
    return None


def finn_oppstart(tittel: str, tekst: str) -> str | None:
    """«Oppstart er januar 2027» i teksten, ellers sesong og år fra tittelen."""
    if m := _OPPSTART.search(tekst or ""):
        verdi = m[1].strip()
        return verdi[0].upper() + verdi[1:]
    if m := _SESONG.search(tittel):
        sesong = "Sommeren" if m[1].lower() in ("sommer", "summer") else "Vinteren"
        return f"{sesong} {m[2]}"
    return None
