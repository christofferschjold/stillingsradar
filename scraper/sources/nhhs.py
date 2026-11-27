"""Kilde: Næringslivsutvalget NHHS (nu.nhhs.no/jobs/).

Listesiden har alle annonsene i HTML-en (sidedeling og filtre skjer i nettleseren),
og hvert kort har ferdige data-attributter: selskap, by, land, frist (ISO), bransje,
type og studieår. Annonsesiden (/jobs/<id>/details) gir beskrivelsen og oppstart.

Siden har ingen robots.txt.
"""

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from scraper.datoer import parse_frist
from scraper.modell import Annonse
from scraper.nett import Klient
from scraper.tekst import normaliser
from scraper.tolking import finn_oppstart

KILDE = "Næringslivsutvalget NHHS"
BASE = "https://www.nu.nhhs.no"
DETALJ_VERSJON = 1

# Kildens typer -> norske navn. Internship presiseres ut fra tittelen (se presiser_type).
TYPER = {"full-time": "Heltid", "part-time": "Deltid", "contract": "Kontrakt", "internship": "Internship"}


# ---------------------------------------------------------------- Lista

def hent(klient: Klient | None = None) -> list[Annonse]:
    klient = klient or Klient()
    return tolk_liste(klient.hent_html(BASE + "/jobs/"))


def tolk_liste(soup: BeautifulSoup) -> list[Annonse]:
    """Gjør alle radene på listesiden om til Annonse-objekter (ingen nettkall)."""
    annonser, sett = [], set()
    for rad in soup.select("a.jb-job-row"):
        url = urljoin(BASE, rad["href"])
        if url in sett:
            continue
        sett.add(url)
        # rad.get("data-x", "") gir "" i stedet for feil hvis attributten mangler.
        d = {navn: (rad.get(f"data-{navn}") or "").strip()
             for navn in ("title", "company", "city", "region", "country", "deadline",
                          "industry", "type", "minyear", "maxyear")}
        tittel = d["title"] or rad.get_text(" ", strip=True)
        frist = parse_frist(d["deadline"])
        annonser.append(Annonse(
            tittel=tittel,
            kilde=KILDE,
            url=url,
            selskap=d["company"] or None,
            stillingstype=presiser_type(d["type"], tittel),
            sted=lag_sted(d["city"], d["region"], d["country"]),
            oppstart=finn_oppstart(tittel, ""),
            frist=frist.frist,
            lopende_frist=frist.lopende,
            trinn=lag_trinn(d["minyear"], d["maxyear"]),
            bransje=d["industry"] or None,
            # Bransjen er med i teksten så relevansordene (f.eks. «consulting») kan treffe.
            tekst=f"Bransje: {d['industry']}" if d["industry"] else "",
        ))
    return annonser


def lag_sted(by: str, region: str, land: str) -> str | None:
    """By (ellers region), pluss land hvis det ikke er Norge.

    «Paris» + «France» -> «Paris, France» (faller ut som «Ikke Oslo»).
    Bare «Norway» -> «Norge» (usikkert sted -> «Sjekk krav»).
    """
    deler = [by or region]
    if land and land.lower() not in ("norway", "norge"):
        deler.append(land)
    elif not deler[0] and land:
        deler = ["Norge"]
    return ", ".join(d for d in deler if d) or None


def lag_trinn(minimum: str, maksimum: str) -> list[int]:
    """«3» og «» -> [3, 4, 5]. «5» og «5» -> [5]. Begge tomme -> [] (ikke oppgitt)."""
    if not minimum and not maksimum:
        return []
    lav = int(minimum) if minimum.isdigit() else 1
    hoy = int(maksimum) if maksimum.isdigit() else 5
    return list(range(lav, hoy + 1))


def presiser_type(kildetype: str, tittel: str) -> str | None:
    """«internship» + sommer/summer i tittelen -> «Sommerinternship» osv."""
    navn = TYPER.get(kildetype.lower(), kildetype or None)
    t = normaliser(tittel)
    if navn == "Internship":
        if re.search(r"sommer|summer", t):
            return "Sommerinternship"
        if re.search(r"vinter|winter", t):
            return "Vinterinternship"
    return navn


# ---------------------------------------------------------------- Annonsesiden

def hent_detaljer(url: str, klient: Klient) -> dict:
    return tolk_detaljer(klient.hent_html(url))


def tolk_detaljer(soup: BeautifulSoup) -> dict:
    """Beskrivelsen og faktafeltene («Entry date:», «Workload:» …) fra annonsesiden."""
    beskrivelse = soup.select_one(".jd-description-body")
    fakta = {}
    # Hvert faktafelt er et eget element med etikett og verdi, så de kan ikke forskyves.
    for felt in soup.select(".jd-meta-item"):
        etikett, verdi = felt.select_one(".jd-meta-label"), felt.select_one(".jd-meta-value")
        if etikett is None or verdi is None:      # «Study year» har sirkler, ikke en verdi
            continue
        tekst = verdi.get_text(" ", strip=True)
        if tekst and tekst != "—":                # «—» betyr at feltet ikke er fylt ut
            fakta[etikett.get_text(" ", strip=True).rstrip(":")] = tekst
    return {
        "beskrivelse": beskrivelse.get_text("\n", strip=True) if beskrivelse else "",
        "fakta": fakta,
    }


def berik(a: Annonse, detaljer: dict) -> None:
    """Legger beskrivelsen og oppstart fra annonsesiden inn i annonsen."""
    a.tekst = "\n".join(d for d in (detaljer["beskrivelse"], a.tekst) if d)
    fakta = detaljer["fakta"]
    a.oppstart = fakta.get("Entry date") or finn_oppstart(a.tittel, a.tekst) or a.oppstart
    if a.frist is None and not a.lopende_frist:
        frist = parse_frist(fakta.get("Application Deadline"))
        a.frist, a.lopende_frist = frist.frist, frist.lopende
