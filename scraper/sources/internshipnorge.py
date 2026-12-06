"""Kilde: Internship Norge (internshipnorge.no).

Forsiden viser alle annonsene på én side (ingen sidedeling), med tittel, type,
selskap, sted, frist og hvilke studieår (trinn) annonsen passer for.
Annonsesiden (/annonse/<slug>) har i tillegg bransje og et utdrag av teksten.
Hele annonseteksten ligger hos arbeidsgiveren, og den henter vi ikke.

robots.txt forbyr /api/ og /admin, så vi leser bare de vanlige sidene.
"""

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from scraper.datoer import parse_frist
from scraper.modell import Annonse
from scraper.nett import Klient
from scraper.tekst import normaliser
from scraper.tolking import er_internship_tittel, finn_oppstart, iso_dato

KILDE = "Internship Norge"
BASE = "https://internshipnorge.no"
# Øk tallet når tolk_detaljer() endres, så gamle cacheoppføringer hentes på nytt.
# 2: publiseringsdato (datePosted) fra annonsesiden.
DETALJ_VERSJON = 2


def _klasse(navn: str) -> str:
    """CSS-velger for et klassenavn uten den tilfeldige endelsen.

    Siden bruker navn som «ListingCard_title__eBwJE». Endelsen kan endre seg
    når siden bygges på nytt, så vi søker på starten: [class*="ListingCard_title__"].
    """
    return f'[class*="{navn}__"]'


def _tekst(rot, navn: str) -> str | None:
    el = rot.select_one(_klasse(navn))
    return el.get_text(" ", strip=True) if el else None


# ---------------------------------------------------------------- Lista

def hent(klient: Klient | None = None) -> list[Annonse]:
    klient = klient or Klient()
    return tolk_liste(klient.hent_html(BASE + "/"))


def tolk_liste(soup: BeautifulSoup) -> list[Annonse]:
    """Gjør alle annonsekortene på forsiden om til Annonse-objekter (ingen nettkall)."""
    annonser, sett = [], set()
    for kort in soup.select("article" + _klasse("ListingCard_card")):
        lenke = kort.select_one(_klasse("ListingCard_title") + " a")
        if lenke is None:
            continue
        url = urljoin(BASE, lenke["href"])
        if url in sett:              # samme annonse to ganger på siden
            continue
        sett.add(url)

        tittel = lenke.get_text(" ", strip=True)
        # «SiMi Consulting As · Oslo» -> selskap og sted
        selskap, _, sted = (_tekst(kort, "ListingCard_meta") or "").partition("·")
        frist = parse_frist(_tekst(kort, "ListingCard_deadlineDate"))
        # Trinn-boksene som er «på» = studieårene annonsen passer for.
        # Selve regelen (mine_trinn) ligger i filtrering.py.
        trinn = [int(b.get_text(strip=True)) for b in kort.select(_klasse("ListingCard_trinnBoxOn"))]

        annonser.append(Annonse(
            tittel=tittel,
            kilde=KILDE,
            url=url,
            selskap=selskap.strip() or None,
            stillingstype=presiser_type(_tekst(kort, "ListingCard_type"), tittel),
            sted=sted.strip() or None,
            oppstart=finn_oppstart(tittel, ""),
            frist=frist.frist,
            lopende_frist=frist.lopende,
            trinn=trinn,
        ))
    return annonser


def presiser_type(kildetype: str | None, tittel: str) -> str | None:
    """Kilden bruker grove typer («Praksis», «Sommerjobb»). Gjør dem mer presise ut fra tittelen:
    internship/summer intern/sommerintern/«intern» i tittelen -> «Internship»,
    «Winternship» eller «winternship» i tittelen -> «Vinterinternship».
    """
    if er_internship_tittel(tittel):
        return "Internship"
    t = normaliser(tittel)
    if (kildetype or "").lower() == "winternship" or re.search(r"winternship|vinterintern", t):
        return "Vinterinternship"
    return kildetype


# ---------------------------------------------------------------- Annonsesiden

def hent_detaljer(url: str, klient: Klient) -> dict:
    return tolk_detaljer(klient.hent_html(url))


def tolk_detaljer(soup: BeautifulSoup) -> dict:
    """Leser det vi trenger fra annonsesiden. Returnerer en enkel ordbok (lagres i cachen)."""
    beskrivelse = soup.select_one(_klasse("ListingDetails_description"))
    # Merkelappene er [frist?], bransje, type, f.eks. ["Frist om 3 dager", "Ingeniør", "Sommerjobb"].
    merkelapper = [p.get_text(" ", strip=True) for p in soup.select(_klasse("ListingDetails_pill"))]
    etiketter = [e.get_text(" ", strip=True) for e in soup.select(_klasse("ListingDetails_factLabel"))]
    verdier = [v.get_text(" ", strip=True) for v in soup.select(_klasse("ListingDetails_factValue"))]
    # Publiseringsdatoen står i strukturerte data (JSON-LD) på siden: "datePosted":"2026-11-21".
    publisert = re.search(r'"datePosted"\s*:\s*"(\d{4}-\d{2}-\d{2})', str(soup))
    return {
        "beskrivelse": beskrivelse.get_text("\n", strip=True) if beskrivelse else "",
        "bransje": merkelapper[-2] if len(merkelapper) >= 2 else None,
        "fakta": dict(zip(etiketter, verdier)),    # {"Søknadsfrist": "...", "Passer for": "..."}
        "publisert": publisert[1] if publisert else None,
    }


def berik(a: Annonse, detaljer: dict) -> None:
    """Legger detaljene fra annonsesiden inn i annonsen."""
    a.bransje = detaljer.get("bransje")
    a.publisert = iso_dato(detaljer.get("publisert"))
    deler = [detaljer["beskrivelse"]]
    if detaljer.get("bransje"):
        deler.append(f"Bransje: {detaljer['bransje']}")
    a.tekst = "\n".join(d for d in deler if d)
    a.oppstart = a.oppstart or finn_oppstart(a.tittel, a.tekst)
    if a.frist is None and not a.lopende_frist:     # frist manglet i lista
        frist = parse_frist(detaljer["fakta"].get("Søknadsfrist"))
        a.frist, a.lopende_frist = frist.frist, frist.lopende
