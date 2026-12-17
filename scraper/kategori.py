"""Kategorien til filteret på nettsiden: «internship» eller «deltid».

Samme regler finnes i docs/app.js (kategoriAv), som bruker dem på stillinger lagt til selv.
Endres noe her, må det endres der også.
"""

import re

from scraper.tekst import normaliser

# Entydige ord, også som del av et lengre ord («revisorpraktikant», «sommerinternship»).
_INTERNSHIP = re.compile(
    r"internship|praktikant|praktikplads|praksisplass|sommerintern|vinterintern|sommerpraktik|"
    r"sommerstudent|sommerjobb?|winternship|\b(summer|winter) (analyst|associate|intern|job)|\bpraktik\b|\bpraksis\b")
# «intern» er også et vanlig norsk ord («intern vikar»), så det teller bare når typen ikke sier noe annet.
_INTERN = re.compile(r"\binterns?\b")
_DELTID = re.compile(r"vikar|deltid|engasjement|midlertidig|studiejob|student|part-time")


def finn_kategori(tittel: str | None, stillingstype: str | None) -> str:
    tittel, type_ = normaliser(tittel), normaliser(stillingstype)
    if _INTERNSHIP.search(f"{tittel} {type_}") or _INTERN.search(type_):
        return "internship"
    if _INTERN.search(tittel) and not _DELTID.search(type_):
        return "internship"
    return "deltid"
