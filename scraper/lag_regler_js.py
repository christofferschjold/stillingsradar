"""Lager supabase/functions/hent-annonse/regler.js fra reglene vi allerede har i Python og YAML.

Edge Function-en («Hent» i «+ Legg til stilling») er skrevet i JavaScript og kan ikke lese
config/filters.yaml. I stedet for å skrive ordlistene to ganger, kopieres de hit automatisk.

Kjør dette når du har endret filters.yaml, config/byer/ eller mønstrene i scraper/:
    python -m scraper.lag_regler_js
og legg ut funksjonen på nytt (se supabase/README.md). En test sier fra hvis fila er utdatert.
"""

import json
import re
from pathlib import Path

from scraper import beskrivelse, datoer, kategori, tekst
from scraper.byer import BYER
from scraper.filtrering import les_config

UT = Path(__file__).resolve().parent.parent / "supabase" / "functions" / "hent-annonse" / "regler.js"

# Python regner æ, ø og å som bokstaver i \w og \b, men det gjør ikke JavaScript. Derfor skrives de om.
_B = r"(?:(?<![\p{L}\p{N}_])(?=[\p{L}\p{N}_])|(?<=[\p{L}\p{N}_])(?![\p{L}\p{N}_]))"


def til_js(monster: re.Pattern) -> dict:
    """Gjør et Python-mønster om til JavaScript (brukes med flagget «u»)."""
    p = monster.pattern.replace(r"[^\W\d_a-zæøå]", r"(?![a-zæøå])\p{L}").replace(r"[^\W\d_]", r"\p{L}")
    p = p.replace("(?P<", "(?<")
    ut, i, i_klasse = "", 0, False                     # i_klasse: er vi inne i [ ... ]?
    while i < len(p):
        to = p[i:i + 2]
        if to[0] == "\\":
            if to == r"\w":
                ut += r"\p{L}\p{N}_" if i_klasse else r"[\p{L}\p{N}_]"
            elif to == r"\W":
                assert not i_klasse, f"\\W inne i [ ] støttes ikke: {p}"
                ut += r"[^\p{L}\p{N}_]"
            elif to == r"\b" and not i_klasse:
                ut += _B
            else:
                ut += to
            i += 2
            continue
        if to[0] == "[":
            i_klasse = True
        elif to[0] == "]":
            i_klasse = False
        ut += to[0]
        i += 1
    return {"m": ut, "f": "iu" if monster.flags & re.IGNORECASE else "u"}


def _sla_sammen(nokkel: str, *under: str) -> list:
    """Ordlistene per område fra alle byene, uten gjentakelser og i samme rekkefølge."""
    ut: dict[str, list[str]] = {}
    for by in BYER:
        d = les_config(by=by).get(nokkel) or {}
        for u in under:
            d = d.get(u) or {}
        for omrade, ord_ in d.items():
            liste = ut.setdefault(omrade, [])
            liste += [str(o) for o in ord_ if str(o) not in liste]
    return [[omrade, ord_] for omrade, ord_ in ut.items()]


def lag() -> str:
    regler = {
        "omradeTittel": _sla_sammen("karriereord"),
        "omradeSelskap": _sla_sammen("relevante_selskaper"),
        "omradeOppgaver": _sla_sammen("fagkrav", "oppgaveord"),
        "maneder": datoer.MANEDER,
        "ikkeNavn": sorted(beskrivelse._IKKE_NAVN),
        "maksTegn": beskrivelse.MAKS_TEGN,
        "minTegn": beskrivelse.MIN_TEGN,
        "monstre": {navn: til_js(m) for navn, m in {
            "metadata": beskrivelse._METADATA, "oppgaver": beskrivelse._OPPGAVER,
            "omStillingen": beskrivelse._OM_STILLINGEN, "nesteDel": beskrivelse._NESTE_DEL,
            "omArbeidet": beskrivelse._OM_ARBEIDET, "kontakt": beskrivelse._KONTAKT,
            "stortOrd": re.compile(beskrivelse._STORT_ORD), "storeOrd": beskrivelse._STORE_ORD,
            "selskapEtter": beskrivelse._SELSKAP_ETTER,
            "epost": tekst._EPOST, "telefon": tekst._TELEFON,
            "internship": kategori._INTERNSHIP, "intern": kategori._INTERN, "deltid": kategori._DELTID,
            "internType": kategori._INTERN_TYPE, "deltidTittel": kategori._DELTID_TITTEL,
            "lopende": datoer._LOPENDE, "fristOrd": datoer._FRIST_ORD,
            "datoTall": datoer._DATO_TALL, "datoOrd": datoer._DATO_ORD,
            "datoUtenAar": datoer._DATO_UTEN_AAR, "datoIso": datoer._DATO_ISO,
        }.items()},
    }
    return ("// LAGET AUTOMATISK av scraper/lag_regler_js.py. Ikke endre denne fila for hånd.\n"
            "export default " + json.dumps(regler, ensure_ascii=False, indent=1) + ";\n")


if __name__ == "__main__":
    UT.write_text(lag(), encoding="utf-8", newline="\n")
    print(f"Skrev {UT}")
