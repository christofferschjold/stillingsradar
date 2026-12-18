"""Kilde: Jobindex (jobindex.dk) – Danmarks største jobbside. Brukes bare for København.

robots.txt blokkerer de fleste filtrerte søk: sidetall (page=), områdekoder (geoareaid=),
alder, sortering, alle søk med «&» og søk med mer enn ett «+». Tillatt er ett område i
adressen og ett søk på ett eller to ord:
    /jobsoegning/storkoebenhavn?q=studentermedhjælper+finans
Vi får da bare de 20 første treffene per søk. Derfor bruker vi flere smale søk i stedet
for å bla, og slår dem sammen på annonsens id.

Treffene ligger som JSON («Stash») i siden, med frist, sted og et kort utdrag.
Vi åpner ikke annonsesidene og lagrer ikke hele annonser.
"""

import copy
import json
import re
import time
from datetime import datetime, timedelta
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup

from scraper.datoer import OSLO
from scraper.modell import Annonse
from scraper.nett import Klient
from scraper.tekst import normaliser

KILDE = "Jobindex"
VENT_NYTT_FORSOK = 20      # sekunder før det ene nye forsøket ved tidsavbrudd
SOK_URL = "https://www.jobindex.dk/jobsoegning/storkoebenhavn?q="

# Ett eller to ord per søk (robots.txt tillater ikke flere).
SOK = [
    "studentermedhjælper finans", "studentermedhjælper finance", "studentermedhjælper økonomi",
    "studentermedhjælper regnskab", "studentermedhjælper revision", "studentermedhjælper analyse",
    "studentermedhjælper controlling", "studentermedhjælper rådgivning",
    "studentermedhjælper forretningsudvikling", "studentermedhjælper strategi",
    "studentermedhjælper bank", "studentermedhjælper risk", "studentermedhjælper compliance",
    "student finance", "student analyst", "student consultant", "student assistant",
    "summer internship", "summer intern", "internship finance", "internship consulting", "internship investment",
    "sommerpraktikant", "praktikant økonomi", "praktikant finans", "praktikant revision", "praktikant analyse",
]


# Alle treffene fra denne kjøringen, før filtrering (kopier). E-postvarslene for København
# slår opp frist og tekst her, uten ekstra kall mot Jobindex.
SISTE_TREFF: list[Annonse] = []


def hent(klient: Klient | None = None) -> list[Annonse]:
    """Kjører alle søkene og returnerer hver annonse én gang."""
    global SISTE_TREFF
    klient = klient or Klient()
    annonser: dict[str, Annonse] = {}
    nytt_forsok = True              # høyst ett nytt forsøk i hele kjøringen
    for sok in SOK:
        try:
            svar = klient.hent(lag_url(sok))
        except (requests.Timeout, requests.ConnectionError):
            if not nytt_forsok:
                raise
            nytt_forsok = False
            print(f"  Jobindex svarte ikke i tide. Prøver én gang til om {VENT_NYTT_FORSOK} sekunder.")
            time.sleep(VENT_NYTT_FORSOK)
            svar = klient.hent(lag_url(sok))
        for a in tolk_side(svar.text):
            annonser.setdefault(a.url, a)       # beholder den første hvis den finnes fra før
    # copy.copy: filtreringen endrer annonsene, men oppslaget skal se dem slik Jobindex ga dem.
    SISTE_TREFF = [copy.copy(a) for a in annonser.values()]
    return list(annonser.values())


def lag_url(sok: str) -> str:
    ord_ = sok.split()
    if len(ord_) > 2:
        raise ValueError(f"robots.txt tillater bare to ord per søk: {sok}")
    return SOK_URL + "+".join(quote(o) for o in ord_)


def tolk_side(html: str) -> list[Annonse]:
    """Leser treffene fra en resultatside (ingen nettkall)."""
    m = re.search(r"var Stash\s*=\s*", html)
    if not m:
        raise RuntimeError("Fant ikke søkeresultatet på siden. Jobindex kan ha endret oppsettet.")
    # raw_decode leser JSON fra starten og stopper der objektet slutter (resten er JavaScript).
    data, _ = json.JSONDecoder().raw_decode(html[m.end():])
    svar = _finn(data, "searchResponse")
    if svar is None:
        raise RuntimeError("Fant ikke «searchResponse». Jobindex kan ha endret oppsettet.")
    return [tolk_treff(t) for t in svar["results"] if not t.get("is_archived")]


def _finn(objekt, nokkel: str):
    """Leter nedover i ordbøkene etter en nøkkel, så vi tåler at plasseringen endres."""
    if isinstance(objekt, dict):
        if nokkel in objekt:
            return objekt[nokkel]
        for verdi in objekt.values():
            if (treff := _finn(verdi, nokkel)) is not None:
                return treff
    return None


def tolk_treff(t: dict) -> Annonse:
    tittel = re.sub(r"\s+", " ", t["headline"]).strip()
    utdrag = [p.get_text(" ", strip=True) for p in BeautifulSoup(t.get("html") or "", "lxml").select("p, li")]
    return Annonse(
        tittel=tittel,
        kilde=KILDE,
        url=t["share_url"],
        selskap=t.get("companytext") or (t.get("company") or {}).get("name"),
        stillingstype=gjett_type(tittel),
        sted=re.sub(r"\b\d{4}(-\d{4})?\s+", "", t.get("area") or "") or None,   # uten postnummer
        frist=lag_frist(t.get("apply_deadline")),
        lopende_frist=bool(t.get("apply_deadline_asap")),
        publisert=t.get("firstdate"),
        tekst="\n".join(u for u in utdrag if u),
    )


def lag_frist(utc: str | None) -> str | None:
    """«2027-01-10T22:59:59Z» (UTC) -> «2027-01-10» i norsk tid. Samme tidssone som dansk tid.

    23:59 og 00:00 betyr at bare datoen er oppgitt (00:00 = ut dagen før).
    """
    if not utc:
        return None
    lokal = datetime.fromisoformat(utc.replace("Z", "+00:00")).astimezone(OSLO)
    if (lokal.hour, lokal.minute) == (23, 59):
        return lokal.date().isoformat()
    if (lokal.hour, lokal.minute) == (0, 0):
        return (lokal.date() - timedelta(days=1)).isoformat()
    return lokal.isoformat(timespec="seconds")


def gjett_type(tittel: str) -> str | None:
    """Jobindex oppgir ikke stillingstype i treffene, så den leses fra tittelen."""
    t = normaliser(tittel)
    if re.search(r"(summer|sommer)\w*[ -]?(intern|praktik)", t):
        return "Sommerinternship"
    # «Intern Revision» og «intern service» er det danske ordet for internal, ikke et internship.
    if re.search(r"\binternships?\b|\binterns?\b(?! (revis|kontrol|service|kommunik|it\b|audit|drift))", t):
        return "Internship"
    if re.search(r"praktik(ant|plads|ophold)?", t):
        return "Praktik"
    if re.search(r"student|studiejob|studerende", t):
        return "Studiejobb"
    return None
