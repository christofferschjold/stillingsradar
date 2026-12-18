"""Finner en stilling på arbeidsgiverens egen stillingsliste (til e-postvarslene).

Rekkefølge for ett selskap:
1. Adressen i config/karrieresider.yaml, hvis selskapet står der (lagt inn av meg eller
   funnet i en tidligere kjøring).
2. Ellers prøver vi offentlige stillingslister fra vanlige rekrutteringssystemer
   (Greenhouse, Lever, SmartRecruiters og Teamtailor, med selskapsnavnet som adresse),
   og deretter karrieresiden på selskapets eget domene (navn.no/.dk/.com, lenken til
   «Karriere»/«Jobs» på forsiden, eller /karriere, /career, /careers, /jobs, /ledige-stillinger, /job).
   Workday, Jobylon, ReachMee, Webcruiter o.l. kan ikke gjettes; de virker når adressen
   står i karrieresider.yaml.

Regler:
- robots.txt sjekkes for hvert nettsted før vi henter noe der. Det som ikke er tillatt, hoppes over.
- Ingen søkemotorer, og aldri LinkedIn eller FINN (se FORBUDT).
- Et treff er sikkert bare når tittelen stemmer tydelig (og selskapet: listen hører til selskapet).
  Usikre treff brukes ikke.
"""

import html
import json
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
import yaml
from bs4 import BeautifulSoup

from scraper.behandling import _SELSKAPSFORMER, _rens
from scraper.datoer import finn_frist_i_tekst, parse_frist
from scraper.nett import Klient
from scraper.tekst import masker_kontakt, normaliser
from scraper.tolking import finn_oppstart

ROT = Path(__file__).resolve().parent.parent
KARRIERESIDER_STI = ROT / "config" / "karrieresider.yaml"
ROBOT_NAVN = "Stillingsradar"           # første ord i User-Agent (det robots.txt sammenlignes med)
MAKS_TEKST = 4000                       # så mye av annonseteksten som lagres
MAKS_JS_SIDER = 30                      # maks sider åpnet i nettleseren per kjøring (de er tunge)

# Nettsteder vi aldri åpner: LinkedIn og FINN forbyr automatisk innhenting, og søkemotorer brukes ikke.
FORBUDT = re.compile(r"(^|\.)(linkedin\.com|lnkd\.in|finn\.no|google\.[a-z.]+|bing\.com|duckduckgo\.com|"
                     r"yahoo\.com|facebook\.com|instagram\.com|twitter\.com|x\.com)$")
# Lenker på forsiden som peker til karrieresiden.
_KARRIERE_LENKE = re.compile(
    r"karriere|career|jobs?\b|jobb(e|ann)?\b|ledige[ -]?(stillinger|job)|stillinger|work[ -]with[ -]us|join[ -]us|"
    r"jobba[ -]hos|arbeid(e)?[ -]hos|job hos|teamtailor|webcruiter|jobylon|reachmee|myworkdayjobs|"
    r"greenhouse|lever\.co|smartrecruiters", re.I)
# Lenker fra karrieresiden videre til selve lista.
_LISTE_LENKE = re.compile(r"ledige|open (positions|roles)|all jobs|alle stillinger|se stillinger|"
                          r"available (positions|jobs)|vacancies|current openings|job openings|søg job", re.I)
STI_GJETT = ["/karriere", "/career", "/careers", "/jobs", "/ledige-stillinger", "/job"]


@dataclass
class Funn:
    """Stillingen hos arbeidsgiveren: lenke og detaljene vi trenger."""
    url: str
    frist: str | None
    lopende: bool
    oppstart: str | None
    tekst: str


@dataclass
class Oppslag:
    funn: Funn | None
    liste_url: str | None        # stillingslista vi fant (None = fant ingen karriereside)


# ---------------------------------------------------------------- Navn og titler

def selskapsnokkel(selskap: str | None) -> str:
    """«Copenhagen Airports A/S» -> «copenhagen airports» (uten selskapsform og tegnsetting)."""
    return _rens(_SELSKAPSFORMER.sub(" ", normaliser(selskap)))


def tittel_lik(a: str | None, b: str | None) -> bool:
    """Tydelig samme tittel: like etter rensing, eller nesten like (minst 90 % likhet)."""
    x, y = _rens(a), _rens(b)
    if not x or not y:
        return False
    return x == y or SequenceMatcher(None, x, y).ratio() >= 0.9


def selskap_likt(a: str | None, b: str | None) -> bool:
    """Samme selskap: like nøkler, eller den ene er den andre med noe foran/bak («NTG» / «NTG Nordic Transport Group»)."""
    x, y = selskapsnokkel(a), selskapsnokkel(b)
    if not x or not y:
        return False
    if x == y:
        return True
    kort, lang = sorted((x, y), key=len)
    return len(kort) >= 4 and re.search(rf"(^| ){re.escape(kort)}( |$)", lang) is not None


def samme_stilling(tittel_a, selskap_a, tittel_b, selskap_b) -> bool:
    """Samme selskap, og samme tittel når selskapsnavnet på slutten er tatt bort:
    «… til Økonomienheden ved Københavns Politi» (Politi) = «… til Økonomienheden» (Københavns Politi)."""
    if not selskap_likt(selskap_a, selskap_b):
        return False

    def uten_selskap(tittel):
        t = _rens(tittel)
        for s in sorted((selskapsnokkel(selskap_a), selskapsnokkel(selskap_b)), key=len, reverse=True):
            t = re.sub(rf" (ved|hos|i|at|til|for|in) {re.escape(s)}$", "", t)
        return t
    a = uten_selskap(tittel_a)
    return bool(a) and a == uten_selskap(tittel_b)


def _slugger(selskap: str) -> list[str]:
    """Adressenavn å prøve: «Copenhagen Airports» -> ["copenhagenairports", "copenhagen-airports"]."""
    ord_ = [o for o in re.sub(r"[^a-z0-9æøå ]", " ", selskapsnokkel(selskap)).split() if o]
    if not ord_:
        return []
    oversett = str.maketrans({"æ": "ae", "ø": "o", "å": "a"})
    sammen = "".join(ord_).translate(oversett)
    slugger = [sammen]
    if len(ord_) > 1:
        slugger.append("-".join(ord_).translate(oversett))
    return slugger


# ---------------------------------------------------------------- config/karrieresider.yaml

def les_karrieresider(sti: Path = KARRIERESIDER_STI) -> dict[str, str]:
    """{selskapsnøkkel: adresse}. Fila kan redigeres for hånd (kommentarer er lov)."""
    if not sti.exists():
        return {}
    data = yaml.safe_load(sti.read_text(encoding="utf-8")) or {}
    return {selskapsnokkel(str(k)): str(v).strip() for k, v in data.items() if v}


def lagre_karriereside(selskap: str, url: str, sti: Path = KARRIERESIDER_STI) -> None:
    """Legger til «Selskap: adresse» nederst i fila (resten av fila, også kommentarene, røres ikke)."""
    if selskapsnokkel(selskap) in les_karrieresider(sti):
        return
    tekst = sti.read_text(encoding="utf-8") if sti.exists() else ""
    if tekst and not tekst.endswith("\n"):
        tekst += "\n"
    # json.dumps gir anførselstegn rundt navnet, så kolon og æøå i navnet ikke ødelegger YAML-en.
    tekst += f"{json.dumps(selskap, ensure_ascii=False)}: {url}\n"
    sti.write_text(tekst, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- robots.txt

class Robots:
    """Husker robots.txt per nettsted i én kjøring."""

    def __init__(self, klient: Klient):
        self.klient = klient
        self.vertene: dict[str, RobotFileParser | None] = {}

    def tillatt(self, url: str) -> bool:
        """True hvis robots.txt tillater oss å hente url. False også når nettstedet ikke svarer."""
        deler = urlparse(url)
        vert = (deler.hostname or "").lower()
        if not vert or FORBUDT.search(vert):
            return False
        nokkel = f"{deler.scheme}://{deler.netloc}"
        if nokkel not in self.vertene:
            self.vertene[nokkel] = self._les(nokkel)
        rp = self.vertene[nokkel]
        return rp is not None and rp.can_fetch(ROBOT_NAVN, url)

    def finnes(self, url: str) -> bool:
        """Svarte nettstedet i det hele tatt (DNS og forbindelse)? Leser robots.txt ved behov."""
        self.tillatt(url)
        deler = urlparse(url)
        return self.vertene.get(f"{deler.scheme}://{deler.netloc}") is not None

    def _les(self, nokkel: str) -> RobotFileParser | None:
        rp = RobotFileParser()
        try:
            svar = self.klient.hent(nokkel + "/robots.txt")
            rp.parse(svar.text.splitlines())
        except requests.HTTPError as feil:
            kode = feil.response.status_code if feil.response is not None else 0
            if kode in (404, 410):
                rp.allow_all = True            # ingen robots.txt = alt er tillatt
            else:
                rp.disallow_all = True         # 401/403/5xx: vær forsiktig, hent ingenting
        except requests.RequestException:
            return None                        # nettstedet finnes ikke eller svarer ikke
        return rp


# ---------------------------------------------------------------- Oppslag

class Arbeidsgiveroppslag:
    """Slår opp stillinger hos arbeidsgiverne. Ett objekt per kjøring (robots.txt huskes)."""

    def __init__(self, klient: Klient | None = None, sti: Path = KARRIERESIDER_STI, nettleser="auto"):
        # Kortere tidsavbrudd enn ellers: mange av adressene vi gjetter, finnes ikke.
        self.klient = klient or Klient(pause=1.5, timeout=10)
        self.robots = Robots(self.klient)
        self.sti = sti
        self.karrieresider = les_karrieresider(sti)
        self.lister: dict[str, str | None] = {}          # selskapsnøkkel -> liste-URL funnet i denne kjøringen
        # Headless Chromium for lister som bare vises med JavaScript. «auto»: bare i ekte
        # kjøringer (ikke når testene gir en falsk klient), og bare hvis Playwright finnes.
        if nettleser == "auto":
            from scraper.nettleser import Nettleser
            nettleser = Nettleser.hvis_tilgjengelig(self.klient, FORBUDT) if klient is None else None
        self.nettleser = nettleser
        self.js_sider = 0          # sider åpnet i nettleseren (til rapporten)
        self.js_treff = 0          # stillinger funnet først etter JavaScript

    def lukk(self) -> None:
        if self.nettleser is not None:
            self.nettleser.lukk()

    def finn(self, selskap: str | None, tittel: str, by: str) -> Oppslag:
        """Leter etter stillingen. Lagrer adressen i karrieresider.yaml når stillingen ble funnet."""
        if not selskap:
            return Oppslag(None, None)
        nokkel = selskapsnokkel(selskap)
        kjent = self.karrieresider.get(nokkel)
        kandidater = [kjent] if kjent else self._gjett(selskap, by)
        funnet_liste = None
        for liste in kandidater:
            try:
                resultat = self._sjekk_liste(liste, selskap, tittel, gjettet=not kjent)
            except Exception as feil:       # én side som oppfører seg rart, skal ikke stoppe kjøringen
                print(f"    {urlparse(liste).hostname}: {type(feil).__name__}")
                continue
            if resultat is None:                 # ikke en stillingsliste for dette selskapet
                continue
            funnet_liste = resultat[0]
            if resultat[1] is not None:
                if not kjent:
                    lagre_karriereside(selskap, funnet_liste, self.sti)
                    self.karrieresider[nokkel] = funnet_liste
                return Oppslag(resultat[1], funnet_liste)
        return Oppslag(None, funnet_liste)

    # ---- Hvilke adresser prøver vi?

    def _gjett(self, selskap: str, by: str) -> list[str]:
        slugger = _slugger(selskap)
        adresser = []
        for s in slugger:
            adresser += [f"https://boards-api.greenhouse.io/v1/boards/{s}/jobs?content=true",
                         f"https://api.lever.co/v0/postings/{s}?mode=json",
                         f"https://api.smartrecruiters.com/v1/companies/{s}/postings",
                         f"https://{s}.teamtailor.com/jobs"]
        land = "dk" if by == "kobenhavn" else "no"
        if slugger:
            adresser += [f"https://www.{slugger[0]}.{land}/", f"https://www.{slugger[0]}.com/"]
        return adresser

    # ---- Én stillingsliste

    def _sjekk_liste(self, url: str, selskap: str, tittel: str,
                     gjettet: bool = True) -> tuple[str, Funn | None] | None:
        """(liste-URL, funn eller None) hvis url er en stillingsliste for selskapet, ellers None.

        gjettet: adressen er gjettet (ikke fra karrieresider.yaml), så vi må sjekke at siden
        faktisk hører til selskapet.
        """
        vert = (urlparse(url).hostname or "").lower()
        if FORBUDT.search(vert) or not self.robots.tillatt(url):
            return None
        if "greenhouse.io" in vert:
            return self._greenhouse(url, tittel)
        if vert == "api.lever.co" or vert == "jobs.lever.co":
            return self._lever(url, tittel)
        if "smartrecruiters.com" in vert:
            return self._smartrecruiters(url, tittel)
        if "myworkdayjobs.com" in vert:
            return self._workday(url, tittel)
        return self._html(url, selskap, tittel, gjettet)

    def _greenhouse(self, url: str, tittel: str):
        if m := re.search(r"greenhouse\.io/(?:v1/boards/)?([\w-]+)", url):
            api = f"https://boards-api.greenhouse.io/v1/boards/{m[1]}/jobs?content=true"
            liste = f"https://boards.greenhouse.io/{m[1]}"
        else:
            return None
        data = self._json(api)
        if data is None or "jobs" not in data:
            return None
        for jobb in data["jobs"]:
            if tittel_lik(jobb.get("title"), tittel):
                tekst = _html_tekst(_html_unescape(jobb.get("content") or ""))
                return liste, _lag_funn(jobb.get("absolute_url") or liste, tittel, tekst)
        return liste, None

    def _lever(self, url: str, tittel: str):
        if not (m := re.search(r"lever\.co/(?:v0/postings/)?([\w-]+)", url)):
            return None
        data = self._json(f"https://api.lever.co/v0/postings/{m[1]}?mode=json")
        if not isinstance(data, list):
            return None
        liste = f"https://jobs.lever.co/{m[1]}"
        for jobb in data:
            if tittel_lik(jobb.get("text"), tittel):
                deler = [jobb.get("descriptionPlain") or ""]
                for l in jobb.get("lists") or []:
                    deler += [l.get("text") or "", _html_tekst(l.get("content") or "")]
                deler.append(jobb.get("additionalPlain") or "")
                return liste, _lag_funn(jobb.get("hostedUrl") or liste, tittel, "\n".join(deler))
        return liste, None

    def _smartrecruiters(self, url: str, tittel: str):
        if not (m := re.search(r"smartrecruiters\.com/(?:v1/companies/)?([\w-]+)", url)):
            return None
        firma = m[1]
        api = f"https://api.smartrecruiters.com/v1/companies/{firma}/postings"
        data = self._json(api + "?q=" + quote(tittel))
        # Et firma som ikke finnes, gir en tom liste; da regnes det ikke som en stillingsliste.
        if not data or not data.get("totalFound"):
            alle = self._json(api)
            if not alle or not alle.get("totalFound"):
                return None
            data = alle
        liste = f"https://jobs.smartrecruiters.com/{firma}"
        for jobb in data.get("content") or []:
            if tittel_lik(jobb.get("name"), tittel):
                detalj = self._json(f"{api}/{jobb['id']}") or {}
                seksjoner = ((detalj.get("jobAd") or {}).get("sections") or {}).values()
                tekst = "\n".join(_html_tekst(s.get("text") or "") for s in seksjoner if isinstance(s, dict))
                return liste, _lag_funn(detalj.get("postingUrl") or f"{liste}/{jobb['id']}", tittel, tekst)
        return liste, None

    def _workday(self, url: str, tittel: str):
        # https://<firma>.wd3.myworkdayjobs.com/[no-NO/]<side> -> /wday/cxs/<firma>/<side>/jobs (POST)
        d = urlparse(url)
        firma = (d.hostname or "").split(".")[0]
        deler = [p for p in d.path.split("/") if p and not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", p)]
        if not deler:
            return None
        base = f"{d.scheme}://{d.netloc}/wday/cxs/{firma}/{deler[0]}"
        if not self.robots.tillatt(base + "/jobs"):
            return None
        data = self.klient.post_json(base + "/jobs", {"appliedFacets": {}, "limit": 20, "offset": 0,
                                                      "searchText": tittel})
        for jobb in data.get("jobPostings") or []:
            if tittel_lik(jobb.get("title"), tittel) and jobb.get("externalPath"):
                info = (self._json(base + jobb["externalPath"]) or {}).get("jobPostingInfo") or {}
                tekst = _html_tekst(info.get("jobDescription") or "")
                funn = _lag_funn(info.get("externalUrl") or url, tittel, tekst)
                if info.get("startDate") and not funn.oppstart:
                    funn.oppstart = info["startDate"][:10]
                return url, funn
        return url, None

    def _html(self, url: str, selskap: str, tittel: str, gjettet: bool = True):
        """Karriereside på eget domene (eller Teamtailor o.l.): finn lenken med stillingstittelen."""
        if not self.robots.finnes(url):
            return None
        side = self._side(url)
        if side is None:
            return None
        # Gjettet adresse: er dette riktig selskap? Navnet må stå i sidetittelen eller logoteksten.
        if gjettet and not _selskap_paa_siden(side, selskap):
            return None
        er_forside = urlparse(url).path in ("", "/")
        if er_forside:
            liste_url, side = self._finn_karriereside(url, side)
            if side is None:
                return None
        else:
            liste_url = url
        if (lenke := _finn_lenke(side, liste_url, tittel)) is None:
            # Kanskje lista ligger én side lenger inn («Se ledige stillinger»).
            for a in side.find_all("a", href=True):
                if _LISTE_LENKE.search(a.get_text(" ")):
                    neste = urljoin(liste_url, a["href"])
                    if neste != liste_url and self._kan_hente(neste) and (ny := self._side(neste)) is not None:
                        liste_url, side = neste, ny
                        lenke = _finn_lenke(side, liste_url, tittel)
                    break
        via_js = False
        if lenke is None:
            # Vanlig henting ga ikke stillingen. Kanskje lista lastes med JavaScript:
            # åpne den samme siden (og eventuelt «Se ledige stillinger» derfra) i nettleseren.
            lenke = self._lenke_med_js(liste_url, tittel)
            via_js = lenke is not None
        if lenke is None or not self._kan_hente(lenke):
            return liste_url, None
        annonse = self._side(lenke)
        funn = _funn_fra_side(annonse, lenke, tittel) if annonse is not None else None
        if funn is None and (js := self._side_js(lenke)) is not None:
            funn = _funn_fra_side(js, lenke, tittel)        # annonsen selv vises bare med JavaScript
            via_js = via_js or funn is not None
        if funn is not None and via_js:
            self.js_treff += 1
        return liste_url, funn

    def _lenke_med_js(self, liste_url: str | None, tittel: str) -> str | None:
        """Lenken til stillingen på lista slik den ser ut etter JavaScript (sikkert treff), ellers None."""
        if not liste_url or self.nettleser is None or not self._kan_hente(liste_url):
            return None
        side = self._side_js(liste_url)
        if side is None:
            return None
        if (lenke := _finn_lenke(side, liste_url, tittel)) is not None:
            return lenke
        for a in side.find_all("a", href=True):
            if _LISTE_LENKE.search(a.get_text(" ")):
                neste = urljoin(liste_url, a["href"])
                if neste != liste_url and self._kan_hente(neste) and (ny := self._side_js(neste)) is not None:
                    return _finn_lenke(ny, neste, tittel)
                break
        return None

    def _finn_karriereside(self, forside_url: str, forside: BeautifulSoup):
        """Karrieresiden: lenken fra forsiden, ellers de vanlige adressene (/karriere, /jobs …)."""
        for a in forside.find_all("a", href=True):
            tekst = f"{a.get_text(' ')} {a['href']}"
            if _KARRIERE_LENKE.search(tekst):
                url = urljoin(forside_url, a["href"])
                if url.startswith("http") and self._kan_hente(url) and (side := self._side(url)) is not None:
                    return url, side
                break
        for sti in STI_GJETT:
            url = urljoin(forside_url, sti)
            if self._kan_hente(url) and (side := self._side(url)) is not None:
                return url, side
        return None, None

    # ---- Hjelpere for nettkall

    def _kan_hente(self, url: str) -> bool:
        vert = (urlparse(url).hostname or "").lower()
        return url.startswith("http") and not FORBUDT.search(vert) and self.robots.tillatt(url)

    def _side(self, url: str) -> BeautifulSoup | None:
        try:
            svar = self.klient.hent(url)
        except requests.RequestException:
            return None
        if "html" not in svar.headers.get("content-type", "html").lower():
            return None
        # Ble vi sendt videre til LinkedIn, FINN o.l., brukes ikke svaret.
        if FORBUDT.search((urlparse(svar.url).hostname or "").lower()):
            return None
        return BeautifulSoup(svar.text, "lxml")

    def _side_js(self, url: str) -> BeautifulSoup | None:
        """Siden etter at JavaScript har kjørt (headless Chromium). Samme regler som _side:
        robots.txt må tillate den, og LinkedIn, FINN o.l. åpnes aldri (heller ikke via omdirigering)."""
        if self.nettleser is None or self.js_sider >= MAKS_JS_SIDER or not self._kan_hente(url):
            return None
        self.js_sider += 1
        svar = self.nettleser.hent_html(url)
        if svar is None:
            return None
        endelig, innhold = svar
        if FORBUDT.search((urlparse(endelig).hostname or "").lower()) or not self.robots.tillatt(endelig):
            return None
        return BeautifulSoup(innhold, "lxml")

    def _json(self, url: str):
        if not self.robots.tillatt(url):
            return None
        try:
            return self.klient.hent_json(url)
        except (requests.RequestException, ValueError):
            return None


# ---------------------------------------------------------------- Tolking av sider

def _html_unescape(tekst: str) -> str:
    return html.unescape(tekst)       # Greenhouse sender HTML-en «escaped» (&lt;p&gt;)


def _html_tekst(html_tekst: str) -> str:
    return BeautifulSoup(html_tekst, "lxml").get_text("\n", strip=True) if html_tekst else ""


def _selskap_paa_siden(side: BeautifulSoup, selskap: str) -> bool:
    """Står selskapsnavnet (uten selskapsform) i <title>, og:site_name eller logoens alt-tekst?"""
    biter = [side.title.get_text(" ") if side.title else ""]
    for meta in side.find_all("meta", attrs={"property": "og:site_name"}):
        biter.append(meta.get("content") or "")
    for img in side.find_all("img", alt=True)[:5]:
        biter.append(img["alt"])
    nokkel = selskapsnokkel(selskap)
    tekst = _rens(" ".join(biter))
    return bool(nokkel) and re.search(rf"(^| ){re.escape(nokkel)}( |$)", tekst) is not None


def _finn_lenke(side: BeautifulSoup, side_url: str, tittel: str) -> str | None:
    """Adressen til lenken som har stillingstittelen som tekst (sikkert treff), ellers None."""
    ren = _rens(tittel)
    for a in side.find_all("a", href=True):
        tekst = re.sub(r"\s+", " ", a.get_text(" ")).strip()
        if not tekst:
            continue
        # Lenketeksten kan ha sted og frist i tillegg: da må tittelen stå først, hel.
        lenketekst = _rens(tekst)
        if tittel_lik(tekst, tittel) or (lenketekst.startswith(ren + " ") and len(lenketekst) <= len(ren) + 60):
            url = urljoin(side_url, a["href"])
            if url.startswith("http"):
                return url
        # Noen lister har tittelen i en overskrift inni lenken.
        for h in a.find_all(re.compile(r"^h[1-6]$")):
            if tittel_lik(h.get_text(" "), tittel):
                return urljoin(side_url, a["href"])
    return None


def _jsonld_stilling(side: BeautifulSoup) -> dict | None:
    """JobPosting fra JSON-LD (schema.org), som de fleste rekrutteringssystemer legger i siden."""
    for skript in side.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(skript.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        kandidater = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
        for k in kandidater:
            if isinstance(k, dict) and "JobPosting" in str(k.get("@type")):
                return k
    return None


def _funn_fra_side(side: BeautifulSoup, url: str, tittel: str) -> Funn | None:
    """Detaljene fra annonsesiden. Tittelen må stå på siden, ellers regnes treffet som usikkert."""
    jobb = _jsonld_stilling(side)
    if jobb:
        if not tittel_lik(jobb.get("title"), tittel):
            return None
        tekst = _html_tekst(_html_unescape(jobb.get("description") or ""))
        funn = _lag_funn(url, tittel, tekst)
        if jobb.get("validThrough"):
            frist = parse_frist(str(jobb["validThrough"]))
            funn.frist, funn.lopende = frist.frist, frist.lopende
        if jobb.get("jobStartDate") and not funn.oppstart:
            funn.oppstart = str(jobb["jobStartDate"])[:10]
        return funn
    overskrifter = [h.get_text(" ") for h in side.find_all(["h1", "h2"])[:5]]
    if side.title:
        overskrifter.append(side.title.get_text(" "))
    if not any(tittel_lik(h, tittel) or _rens(tittel) in _rens(h) for h in overskrifter):
        return None
    for fjern in side(["script", "style", "nav", "header", "footer", "noscript"]):
        fjern.decompose()
    hoved = side.find("main") or side.find("article") or side.body or side
    return _lag_funn(url, tittel, hoved.get_text("\n", strip=True))


def _lag_funn(url: str, tittel: str, tekst: str) -> Funn:
    """Frist og oppstart fra teksten. Teksten lagres uten e-poster og telefonnumre, og forkortet."""
    tekst = masker_kontakt(tekst or "")[:MAKS_TEKST]
    frist = finn_frist_i_tekst(tekst)
    return Funn(url=url, frist=frist.frist, lopende=frist.lopende,
                oppstart=finn_oppstart(tittel, tekst), tekst=tekst)
