"""Kategorien til filteret på nettsiden: «internship» eller «deltid». Hver annonse får nøyaktig én.

Rekkefølge (den første regelen som treffer, bestemmer):
  1. Entydig internship-ord i tittelen eller typen («internship», «praktikant», «summer associate»).
  2. Stillingstypen: «Praktik»/«Intern» -> internship, «Studiejobb»/«Deltid»/«Vikariat» -> deltid.
  3. Svakere ord i tittelen («intern», «praktik»), hvis tittelen ikke også sier vikar eller deltid.
  4. Ellers deltid.

Samme regler finnes i docs/app.js (kategoriAv) og supabase/functions/hent-annonse/tolk.js
(finnKategori, som får mønstrene herfra via lag_regler_js). Endres noe her, må de følge med.
"""

import re

from scraper.tekst import normaliser

KATEGORIER = ("internship", "deltid")

# 1. Entydige ord, også som del av et lengre ord («revisorpraktikant», «sommerinternship»).
_INTERNSHIP = re.compile(
    r"internship|praktikant|praktikplads|praksisplass|sommerintern|vinterintern|sommerpraktik|"
    r"sommerstudent|sommerjobb?|sommervikar|sommertrainee|sommerprogram|winternship|"
    r"\b(summer|winter) (analyst|associate|intern|job|trainee|program)")
# 2. Stillingstypen.
_INTERN_TYPE = re.compile(r"\binterns?\b|\bpraktik\b|\bpraksis\b")
_DELTID = re.compile(r"vikar|deltid|engasjement|midlertidig|studiejob|student|part-time")
# 3. Svake ord i tittelen. «Intern Revision» og «intern kontroll» betyr «internal», og
#    «AI i praksis» er ikke en praksisplass.
_INTERN = re.compile(
    r"\binterns?\b(?! (revis|kontrol|service|kommunik|it\b|audit|drift|controller))|\bpraktik\b|(?<!\bi )\bpraksis\b")
_DELTID_TITTEL = re.compile(r"vikar|deltid|engasjement|midlertidig")


def finn_kategori(tittel: str | None, stillingstype: str | None) -> str:
    tittel, type_ = normaliser(tittel), normaliser(stillingstype)
    if _INTERNSHIP.search(f"{tittel} {type_}") or _INTERN_TYPE.search(type_):
        return "internship"
    if _DELTID.search(type_):
        return "deltid"
    if _INTERN.search(tittel) and not _DELTID_TITTEL.search(tittel):
        return "internship"
    return "deltid"
