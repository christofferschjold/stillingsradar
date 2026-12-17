"""Kilde: NAV / arbeidsplassen.no, via det åpne stillingsfeed-API-et.

Slik virker feeden (https://navikt.github.io/pam-stilling-feed/):
- Den er en strøm av ENDRINGER i alle stillingsannonser i Norge, eldste først,
  1000 per side. Hver side peker til neste med «next_url».
- Hver oppføring har tittel, arbeidsgiver, kommune og status (ACTIVE/INACTIVE),
  så vi kan velge ut kandidater uten å åpne hver annonse.
- Detaljene (/api/v1/feedentry/<uuid>) har frist, oppstart, arbeidssted, type osv.

Fordi feeden bare viser endringer, husker vi mellom kjøringene:
- hvor langt vi har lest (neste_url), og
- hvilke annonser som er kandidater (aktive, i Oslo, med riktig type i tittelen).
Dette ligger i data/nav_tilstand.json. Første kjøring leser STARTDAGER bakover.
"""

import json
import os
import re
from datetime import datetime, timedelta
from email.utils import format_datetime
from pathlib import Path

from bs4 import BeautifulSoup

from scraper.datoer import naa_oslo, parse_frist
from scraper.filtrering import last_regler, tittel_kan_passe
from scraper.modell import Annonse
from scraper.nett import Klient
from scraper.tekst import Ordliste, normaliser
from scraper.tolking import er_internship_tittel, iso_dato

KILDE = "NAV / arbeidsplassen.no"
BASE = "https://pam-stilling-feed.nav.no"
DETALJ_VERSJON = 2          # 2: publiseringsdato (published) tas med
TILSTAND_STI = Path(__file__).resolve().parent.parent.parent / "data" / "nav_tilstand.json"

STARTDAGER = 60          # første kjøring: les så mange dager bakover
MAKS_SIDER = 300         # sikkerhetsgrense per kjøring (60 dager er ca. 150 sider)

# Søkeordene fra SPEC.md (som FINN-søkene). Sjekkes mot tittelen; * = hva som helst.
SOKEORD = ["*internship*", "*sommerjobb*", "*sommerstudent*", "*vikar*", "*midlertidig*", "*student*"]

_token: str | None = None   # huskes mellom forespørslene i samme kjøring
# Indeksen fra denne kjøringen (brukes av e-postvarslene). None hvis NAV ikke er lest.
SISTE_INDEKS: dict | None = None


# ---------------------------------------------------------------- Token

def hent_token(klient: Klient) -> str:
    """Eget token fra miljøvariabelen NAV_TOKEN hvis den finnes, ellers det offentlige tokenet.

    Det offentlige tokenet byttes ut av NAV innimellom, så vi henter det på nytt hver kjøring.
    """
    global _token
    if _token is None:
        _token = os.environ.get("NAV_TOKEN") or _hent_offentlig_token(klient)
    return _token


def _hent_offentlig_token(klient: Klient) -> str:
    tekst = klient.hent(BASE + "/api/publicToken").text
    if m := re.search(r"(ey[\w\-.]{20,})", tekst):      # tokenet er en JWT, som starter med «ey»
        return m[1]
    raise RuntimeError("Fant ikke det offentlige tokenet i svaret fra NAV")


def _hoder(klient: Klient, ekstra: dict | None = None) -> dict:
    return {"Authorization": f"Bearer {hent_token(klient)}", "Accept": "application/json", **(ekstra or {})}


# ---------------------------------------------------------------- Feeden

def les_tilstand(sti: Path = TILSTAND_STI) -> dict:
    if sti.exists():
        return json.loads(sti.read_text(encoding="utf-8"))
    return {"neste_url": None, "kandidater": {}}


def skriv_tilstand(tilstand: dict, sti: Path = TILSTAND_STI) -> None:
    sti.parent.mkdir(parents=True, exist_ok=True)
    sti.write_text(json.dumps(tilstand, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


def lag_kandidatfilter():
    """Funksjon som avgjør om en oppføring i feeden er en kandidat (bare tittel og kommune)."""
    regler = last_regler()
    sok = Ordliste(SOKEORD)

    def tittel_ok(tittel: str | None) -> bool:
        t = normaliser(tittel)
        riktig_type = (sok.forste_treff(t) or regler.stillingstype.forste_treff(t)
                       or regler.stillingstype_tittel.forste_treff(t))
        # Hovedregelen: fagord i tittelen (eller internship, som vurderes senere).
        return bool(riktig_type and tittel_kan_passe(tittel, None, regler))

    def er_kandidat(oppforing: dict) -> bool:
        if oppforing.get("status") != "ACTIVE":
            return False
        kommune = (oppforing.get("municipal") or "").upper()
        if kommune not in ("OSLO", "", "?"):            # ukjent kommune: ta med, sjekk senere
            return False
        return tittel_ok(oppforing.get("title"))

    er_kandidat.tittel_ok = tittel_ok     # brukes til å rydde i gamle kandidater
    return er_kandidat


def oppdater_kandidater(kandidater: dict, items: list[dict], er_kandidat,
                        indeks: dict | None = None) -> None:
    """Går gjennom én side i feeden: legger til nye kandidater og fjerner de som ikke er det lenger.

    indeks (valgfri): alle AKTIVE annonser i Oslo-området, {uuid: [tittel, arbeidsgiver]}.
    Brukes til å finne detaljer for stillinger fra e-postvarslene (scraper/sources/epostvarsler.py).
    """
    for item in items:
        o = item["_feed_entry"]
        if er_kandidat(o):
            kandidater[o["uuid"]] = {"tittel": o["title"], "selskap": o.get("businessName"),
                                     "kommune": o.get("municipal"), "sist_endret": o["sistEndret"]}
        else:
            # Ble inaktiv, flyttet fra Oslo eller fikk ny tittel -> ikke kandidat lenger.
            kandidater.pop(o["uuid"], None)
        if indeks is not None:
            if o.get("status") == "ACTIVE" and (o.get("municipal") or "").upper() in INDEKS_KOMMUNER:
                indeks[o["uuid"]] = [o.get("title"), o.get("businessName")]
            else:
                indeks.pop(o["uuid"], None)


# ---------------------------------------------------------------- Indeks til e-postvarslene

INDEKS_STI = TILSTAND_STI.parent / "nav_indeks.json"
# Oslo-området (e-postvarslene regner disse som Oslo). Tom/ukjent kommune tas også med.
INDEKS_KOMMUNER = {"OSLO", "BÆRUM", "ASKER", "LILLESTRØM", "LØRENSKOG", "NORDRE FOLLO", "", "?"}


def les_indeks(sti: Path = INDEKS_STI) -> dict | None:
    """{uuid: [tittel, arbeidsgiver]}, eller None hvis indeksen ikke er bygd ennå."""
    if not sti.exists():
        return None
    return json.loads(sti.read_text(encoding="utf-8"))["annonser"]


def skriv_indeks(indeks: dict, sti: Path = INDEKS_STI) -> None:
    # Én annonse per linje, så endringene mellom kjøringene blir små i git.
    linjer = [f"  {json.dumps(u)}: {json.dumps(v, ensure_ascii=False)}" for u, v in sorted(indeks.items())]
    tekst = '{"annonser": {\n' + ",\n".join(linjer) + "\n}}\n"
    sti.parent.mkdir(parents=True, exist_ok=True)
    sti.write_text(tekst, encoding="utf-8", newline="\n")


def bygg_indeks(klient: Klient, naa: datetime, sti: Path = INDEKS_STI) -> dict:
    """Engangsjobb: leser feeden STARTDAGER tilbake og lager indeksen. Senere holdes den
    oppdatert av den vanlige lesingen (les_feed), så dette skjer bare når fila mangler."""
    tilstand = {"neste_url": None, "kandidater": {}}
    indeks: dict = {}
    print(f"  Bygger NAV-indeksen for e-postvarslene (engangsjobb, {STARTDAGER} dager tilbake) …")
    les_feed(klient, tilstand, lambda o: False, naa, indeks, maks_sider=MAKS_SIDER * 2)
    skriv_indeks(indeks, sti)
    print(f"  NAV-indeksen har {len(indeks)} aktive annonser i Oslo-området")
    return indeks


def les_feed(klient: Klient, tilstand: dict, er_kandidat, naa: datetime,
             indeks: dict | None = None, maks_sider: int = MAKS_SIDER) -> int:
    """Leser feeden fra der vi slapp (eller STARTDAGER tilbake) til slutten. Returnerer antall sider."""
    url = tilstand["neste_url"]
    ekstra = None
    if url is None:
        start = naa - timedelta(days=STARTDAGER)
        # If-Modified-Since krever datoformatet fra e-post (RFC 1123), f.eks. «Sat, 1 Jun 2024 …».
        ekstra = {"If-Modified-Since": format_datetime(start)}
        url = "/api/v1/feed"

    for sider in range(1, maks_sider + 1):
        side = klient.hent_json(BASE + url, headers=_hoder(klient, ekstra))
        oppdater_kandidater(tilstand["kandidater"], side["items"], er_kandidat, indeks)
        # Den siste siden kan få flere oppføringer senere, så neste gang leser vi den igjen.
        tilstand["neste_url"] = f"/api/v1/feed/{side['id']}"
        if not side.get("next_id"):
            return sider
        url, ekstra = side["next_url"], None
        if sider % 25 == 0:
            print(f"  … lest {sider} sider av feeden")
    print(f"  Stoppet etter {maks_sider} sider (fortsetter neste kjøring)")
    return maks_sider


def hent(klient: Klient | None = None, tilstand_sti: Path = TILSTAND_STI,
         naa: datetime | None = None, indeks_sti: Path | None = None) -> list[Annonse]:
    """Oppdaterer kandidatene fra feeden og gjør dem om til annonser (detaljene hentes senere).

    Indeksen til e-postvarslene oppdateres i samme lesing (ingen ekstra kall). Mangler
    indeksfila, bygges den først (én gang). Testene sender tilstand_sti uten indeks_sti,
    og da røres ikke indeksen.
    """
    global SISTE_INDEKS
    klient = klient or Klient()
    naa = naa or naa_oslo()
    if indeks_sti is None and tilstand_sti == TILSTAND_STI:
        indeks_sti = INDEKS_STI
    indeks = None
    if indeks_sti is not None:
        indeks = les_indeks(indeks_sti)
        if indeks is None:
            indeks = bygg_indeks(klient, naa, indeks_sti)
    tilstand = les_tilstand(tilstand_sti)
    er_kandidat = lag_kandidatfilter()
    # Rydd i kandidater fra før reglene ble endret (feeden viser bare nye endringer).
    tilstand["kandidater"] = {u: k for u, k in tilstand["kandidater"].items()
                              if er_kandidat.tittel_ok(k["tittel"])}
    sider = les_feed(klient, tilstand, er_kandidat, naa, indeks)
    skriv_tilstand(tilstand, tilstand_sti)
    if indeks is not None:
        skriv_indeks(indeks, indeks_sti)
        SISTE_INDEKS = indeks
    print(f"  Leste {sider} side(r) av feeden. Kandidater i Oslo: {len(tilstand['kandidater'])}")
    return [
        Annonse(
            tittel=k["tittel"],
            kilde=KILDE,
            url=f"https://arbeidsplassen.nav.no/stillinger/stilling/{uuid}",
            selskap=k["selskap"],
            # Kommunen fra feeden («OSLO»); erstattes med arbeidsstedet fra detaljene.
            sted=(k["kommune"] or "").title() or None,
            versjon=k["sist_endret"],
        )
        for uuid, k in tilstand["kandidater"].items()
    ]


# ---------------------------------------------------------------- Detaljene

def hent_detaljer(url: str, klient: Klient) -> dict:
    uuid = url.rstrip("/").split("/")[-1]
    return tolk_detaljer(klient.hent_json(f"{BASE}/api/v1/feedentry/{uuid}", headers=_hoder(klient)))


def tolk_detaljer(oppforing: dict) -> dict:
    """Plukker ut feltene vi trenger (ikke kontaktpersoner o.l.), så cachen holdes liten."""
    j = oppforing.get("ad_content") or {}
    steder = []
    for sted in j.get("workLocations") or []:
        navn = (sted.get("city") or sted.get("municipal") or "").title()
        if navn and navn not in steder:
            steder.append(navn)
    beskrivelse = BeautifulSoup(j.get("description") or "", "lxml").get_text("\n", strip=True)
    yrker = [" / ".join(x for x in (k.get("level1"), k.get("level2")) if x)
             for k in j.get("occupationCategories") or []]
    return {
        "status": oppforing.get("status"),
        "tittel": j.get("title"),
        "stillingstittel": j.get("jobtitle"),
        "arbeidsgiver": (j.get("employer") or {}).get("name"),
        "type": j.get("engagementtype"),          # Fast, Vikariat, Engasjement, Sesong …
        "omfang": j.get("extent"),                # Heltid / Deltid
        "oppstart": j.get("starttime"),
        "frist": j.get("applicationDue"),
        "steder": steder,
        "yrke": yrker,
        "beskrivelse": beskrivelse,
        "publisert": j.get("published"),
    }


def berik(a: Annonse, d: dict) -> None:
    """Legger detaljene inn i annonsen."""
    a.selskap = d["arbeidsgiver"] or a.selskap
    a.publisert = iso_dato(d.get("publisert"))
    a.sted = ", ".join(d["steder"]) or a.sted
    a.stillingstype = presiser_type(d["type"], a.tittel)
    a.oppstart = _ren_oppstart(d["oppstart"])
    frist = parse_frist(_ren_frist(d["frist"]))
    a.frist, a.lopende_frist = frist.frist, frist.lopende
    deler = [d["beskrivelse"]]
    if d["stillingstittel"]:
        deler.append(f"Stillingstittel: {d['stillingstittel']}")
    if d["yrke"]:
        deler.append("Yrke: " + "; ".join(d["yrke"]))
    if d["omfang"]:
        deler.append(f"Omfang: {d['omfang']}")
    a.tekst = "\n".join(x for x in deler if x)
    # Bransje = nivå 2 av NAVs FØRSTE yrkeskategori («Økonomi, statistikk og regnskap»).
    # Nivå 1 («Kontor og økonomi») er for bredt, og senere kategorier er ofte bare
    # tilleggskategorier (en ingeniørannonse kan også ha «Økonomi» som nr. 2).
    a.bransje = d["yrke"][0].split(" / ")[-1] if d["yrke"] else None
    # NAVs «Fast» ignoreres når tittelen sier noe annet («Forretningsutvikler (vikariat)»).
    # Da gjelder arbeidsperiode-regelen i stedet.
    midlertidig_tittel = re.search(r"vikariat|midlertidig|engasjement", normaliser(a.tittel))
    a.fast_stilling = (d["type"] or "").lower() == "fast" and not midlertidig_tittel


def presiser_type(nav_type: str | None, tittel: str) -> str | None:
    """NAVs type («Vikariat», «Sesong» …), men «Internship» eller «Sommerjobb» ut fra tittelen."""
    if er_internship_tittel(tittel):
        return "Internship"
    t = normaliser(tittel)
    if re.search(r"sommerjobb|sommervikar|sommerstudent", t):
        return "Sommerjobb"
    return nav_type or None


def _ren_frist(frist: str | None) -> str | None:
    """NAV skriver noen ganger «2026-12-15T00:00:00». Kl. 00:00 betyr her «ingen klokkeslett»."""
    if frist and re.fullmatch(r"\d{4}-\d{2}-\d{2}T00:00(:00)?(\.0+)?([+-]\d{2}:\d{2}|Z)?", frist):
        return frist[:10]
    return frist


def _ren_oppstart(oppstart: str | None) -> str | None:
    """«etter avtale» -> «Etter avtale». Tom tekst -> None."""
    tekst = (oppstart or "").strip()
    return tekst[0].upper() + tekst[1:] if tekst else None
