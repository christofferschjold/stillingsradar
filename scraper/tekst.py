"""Tekstnormalisering og ordmatching for nøkkelordreglene i config/filters.yaml."""

import re
import unicodedata

# Typografiske apostrofer som skal behandles som vanlig ' («master’s» -> «master's»).
_APOSTROFER = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "`": "'", "´": "'"})


def normaliser(tekst: str | None) -> str:
    """Gjør teksten klar for matching: små bokstaver, like apostrofer og mellomrom."""
    if not tekst:
        return ""
    # NFC: «å» skrevet som a + ring blir ett tegn, så det matcher «å» i ordlistene.
    t = unicodedata.normalize("NFC", tekst)
    t = t.translate(_APOSTROFER).lower()
    t = re.sub(r"\bm\s*&\s*a\b", "m&a", t)   # «M & A» -> «m&a»
    t = re.sub(r"(\d)\s*%", r"\1 %", t)       # «100%» -> «100 %» (som i ordlisten)
    t = re.sub(r"\s+", " ", t)                # linjeskift, tab og hardt mellomrom -> ett mellomrom
    return t.strip()


def lag_monster(ord_: str) -> re.Pattern:
    """Lager et regex-mønster for ett ord eller én frase fra filters.yaml.

    - Hele ord: (?<!\\w) og (?!\\w) betyr «ingen bokstav/tall rett før/etter».
    - * betyr «hvilke som helst bokstaver her» (\\w*).
    - Mellomrom i en frase treffer ett eller flere mellomrom.
    """
    deler = normaliser(ord_).split("*")
    # re.escape gjør spesialtegn som + og . til vanlige tegn («2+ years»).
    deler_regex = [r"\s+".join(re.escape(w) for w in del_.split(" ")) for del_ in deler]
    kropp = r"\w*".join(deler_regex)
    return re.compile(rf"(?<!\w){kropp}(?!\w)")


class Ordliste:
    """En liste med ord fra filters.yaml, ferdig gjort om til regex-mønstre.

    Teksten som sendes inn, må allerede være normalisert med normaliser()
    (det gjøres én gang per annonse, ikke én gang per ord).
    """

    def __init__(self, ord_: list | None):
        # str() fordi YAML kan lese enkelte ord som tall eller True/False.
        self.monstre = [(str(o), lag_monster(str(o))) for o in (ord_ or [])]

    def treff(self, tekst: str) -> list[str]:
        """Alle ord i lista som finnes i teksten."""
        return [o for o, m in self.monstre if m.search(tekst)]

    def forste_treff(self, tekst: str) -> str | None:
        """Det første ordet som finnes i teksten, eller None."""
        for o, m in self.monstre:
            if m.search(tekst):
                return o
        return None
