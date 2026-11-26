"""Kilde: NNU CBS (nnu-cbs.dk) – Norske Næringslivsutvalget ved CBS.

Siden er WordPress. Annonsene er innlegg, og «Aktiv»/«Utgått» er kategorier.
Vi bruker WordPress sitt åpne API (/wp-json/) i stedet for å lese HTML:
det gir tittel, lenke, publiseringsdato og HELE annonseteksten i én forespørsel,
så vi trenger ikke åpne hver annonseside.
"""

import html
import re
from datetime import date

from bs4 import BeautifulSoup

from scraper.datoer import MANEDER, finn_frist_i_tekst
from scraper.modell import Annonse
from scraper.nett import Klient
from scraper.tekst import normaliser

KILDE = "NNU CBS"
API = "https://nnu-cbs.dk/wp-json/wp/v2"
AKTIV_SLUG = "uncategorized"     # kategorien som heter «Aktiv» på siden

# Byer vi ser etter i teksten når annonsen ikke har en egen «Sted:»-linje.
KJENTE_STEDER = [
    "Oslo", "Bergen", "Trondheim", "Stavanger", "Drammen", "Kristiansand", "Tromsø",
    "Bodø", "Ålesund", "Hønefoss", "Fredrikstad", "Sandnes", "Haugesund", "Tønsberg",
    "Moss", "Hamar", "Lillehammer", "Molde", "Gjøvik", "Arendal", "Skien",
    "Fornebu", "Lysaker", "Sandvika", "Asker", "Lillestrøm",
    "København", "Copenhagen", "Stockholm", "London",
]

_MANED = "|".join(sorted(MANEDER, key=len, reverse=True))
# «Sted: Oslo/Stavanger» på en egen linje
_STED_LINJE = re.compile(r"^\s*(?:sted|arbeidssted|lokasjon|location|kontor)\s*:\s*(.{2,60}?)\s*$",
                         re.IGNORECASE | re.MULTILINE)
# «Oppstart er januar 2027», «Oppstart: 4. januar 2027», «oppstart 01.01.2027»
_OPPSTART = re.compile(
    rf"(?<!\w)oppstart\w*\s*(?:er|blir|i|:)?\s*:?\s*"
    rf"((?:\d{{1,2}}\.\s*)?(?:{_MANED})\w*\s+\d{{4}}|\d{{1,2}}\.\d{{1,2}}\.\d{{2,4}})",
    re.IGNORECASE,
)
# «Summer Internship 2027» / «Vinter 2027» i tittelen
_SESONG = re.compile(r"(?<!\w)(sommer|summer|vinter|winter)\D{0,30}?(20\d\d)", re.IGNORECASE)
# Ord som markerer at selskapsnavnet er slutt i tittelen
_TYPEORD = re.compile(r"\s(?:summer|sommer\w*|winter|vinter\w*|intern\w*|trainee\w*|"
                      r"praktikant\w*|student\w*|graduate\w*)(?!\w)", re.IGNORECASE)


def hent(klient: Klient | None = None) -> list[Annonse]:
    """Henter alle innlegg i kategorien «Aktiv» og gjør dem om til annonser."""
    klient = klient or Klient()
    kategorier = klient.hent_json(f"{API}/categories", params={"slug": AKTIV_SLUG})
    if not kategorier:
        raise RuntimeError(f"Fant ikke kategorien «{AKTIV_SLUG}» på {KILDE}")
    kategori_id = kategorier[0]["id"]

    poster, side = [], 1
    while True:   # API-et deler opp i sider på maks 100 innlegg
        svar = klient.hent(f"{API}/posts", params={
            "categories": kategori_id, "per_page": 100, "page": side,
            "_fields": "id,date,link,title,content",
        })
        poster += svar.json()
        if side >= int(svar.headers.get("X-WP-TotalPages", 1)):
            break
        side += 1
    return [tolk_post(p) for p in poster]


def tolk_post(post: dict) -> Annonse:
    """Gjør ett innlegg fra WordPress-API-et om til en Annonse (ingen nettkall)."""
    tittel = _ren_tekst(post["title"]["rendered"])
    # get_text("\n") beholder linjeskift mellom avsnitt, så «Sted: …» blir en egen linje.
    tekst = BeautifulSoup(post["content"]["rendered"], "lxml").get_text("\n")
    tekst = re.sub(r"[ \t\xa0]+", " ", tekst)
    tekst = re.sub(r"\s*\n\s*", "\n", tekst).strip()
    publisert = date.fromisoformat(post["date"][:10])
    frist = finn_frist_i_tekst(tekst, referanse=publisert)
    sted, sted_fra_linje = finn_sted(tekst)

    return Annonse(
        tittel=tittel,
        kilde=KILDE,
        url=post["link"],
        selskap=gjett_selskap(tittel),
        stillingstype=gjett_stillingstype(tittel),
        sted=sted,
        oppstart=finn_oppstart(tittel, tekst),
        frist=frist.frist,
        lopende_frist=frist.lopende,
        tekst=tekst,
        # Byer nevnt i teksten kan stå i en selskapsbeskrivelse -> «Sjekk krav».
        kildemerknader=[] if sted is None or sted_fra_linje else ["Sted gjettet fra byer i teksten"],
    )


def _ren_tekst(html_tekst: str) -> str:
    """Fjerner HTML-tagger og gjør &amp; o.l. om til vanlige tegn."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", html_tekst))).strip()


def gjett_selskap(tittel: str) -> str | None:
    """Selskapsnavnet står bare i tittelen. Tre mønstre, prøvd i rekkefølge:
    «EY søker …», «… hos BDO …», «Capgemini Invent Summer Internship …».
    """
    if m := re.search(r"^(.*?)\s+søker\s", tittel, re.IGNORECASE):
        # «Student og nysgjerrig på revisjon? PwC søker …» -> ta biten etter siste ?/!/:/|
        return re.split(r"[?!:|]", m[1])[-1].strip() or None
    if m := re.search(r"\bhos\s+(.+?)(?:\s+i\s|\s*[!?.,|]|$)", tittel):
        return m[1].strip()
    if m := _TYPEORD.search(tittel):
        return tittel[: m.start()].strip(" -–|:") or None
    return None


def gjett_stillingstype(tittel: str) -> str | None:
    """Gjetter stillingstype ut fra ord i tittelen."""
    t = normaliser(tittel)
    if re.search(r"sommerstudent", t):
        return "Sommerstudent"
    if re.search(r"sommerjobb|summer job", t):
        return "Sommerjobb"
    if re.search(r"vinter|winter|jule", t) and "intern" in t:
        return "Vinterinternship"
    if re.search(r"sommer|summer", t) and "intern" in t:
        return "Sommerinternship"
    if "intern" in t:
        return "Internship"
    if "trainee" in t:
        return "Trainee"
    if "graduate" in t:
        return "Graduate"
    return None


def finn_sted(tekst: str) -> tuple[str | None, bool]:
    """Returnerer (sted, fra_linje).

    fra_linje er True når stedet kom fra en egen «Sted: …»-linje (sikkert),
    og False når det er satt sammen av kjente byer nevnt i teksten (usikkert).
    """
    if m := _STED_LINJE.search(tekst):
        return m[1], True
    funnet = [s for s in KJENTE_STEDER if re.search(rf"(?<!\w){s}(?!\w)", tekst)]
    return (", ".join(funnet) or None), False


def finn_oppstart(tittel: str, tekst: str) -> str | None:
    """«Oppstart er januar 2027» i teksten, ellers sesong og år fra tittelen."""
    if m := _OPPSTART.search(tekst):
        verdi = m[1].strip()
        return verdi[0].upper() + verdi[1:]
    if m := _SESONG.search(tittel):
        sesong = "Sommeren" if m[1].lower() in ("sommer", "summer") else "Vinteren"
        return f"{sesong} {m[2]}"
    return None
