"""Kilde: The Hub (thehub.io) – stillinger i nordiske startups. Brukes for Oslo og København.

The Hub har sagt skriftlig ja til at vi henter stillingene via RSS og API (se SPEC.md).
Vi åpner aldri nettsidene deres.

- RSS: ett kall per land per kjøring. Gir tittel, tekst, lenke, selskap og dato, men ikke sted.
- Stedet leses fra tittelen, ellers fra teksten. Er det ikke tydelig, spør vi API-et om den ene
  stillingen, men først når den har passert alle de vanlige reglene (avklar_sted, kalt av main.py).
  Svaret huskes i detaljcachen, så samme stilling slås bare opp én gang.
"""

import re
from email.utils import parsedate_to_datetime

from lxml import etree

from scraper.datoer import OSLO, finn_frist_i_tekst
from scraper.filtrering import les_config, med_ascii
from scraper.modell import Annonse
from scraper.nett import Klient
from scraper.sources.epostvarsler import gjett_type
from scraper.tekst import Ordliste, normaliser
from scraper.tolking import finn_oppstart

KILDE = "The Hub"
RSS_URL = "https://api.thehub.io/feeds/{land}/rss/jobs"
API_URL = "https://api.thehub.io/v2/jobs"
DETALJ_VERSJON = 1
MAKS_OPPSLAG = 15                 # oppslag i API-et per by per kjøring
BYNAVN = {"oslo": "Oslo", "kobenhavn": "København"}
_DC = "{http://purl.org/dc/elements/1.1/}creator"

# Byer utenfor Oslo og København. Står en av dem også i teksten, er stedet ikke tydelig.
_ANDRE = Ordliste([
    "aarhus", "århus", "odense", "aalborg", "ålborg", "esbjerg", "kolding", "vejle", "horsens", "randers",
    "herning", "silkeborg", "viborg", "svendborg", "roskilde", "bergen", "trondheim", "stavanger", "sandnes",
    "tromsø", "kristiansand", "drammen", "fredrikstad", "ålesund", "bodø", "stockholm", "göteborg",
    "gothenburg", "malmö", "malmø", "lund", "uppsala", "helsinki", "reykjavik", "london", "berlin", "hamburg",
    "munich", "amsterdam", "paris", "madrid", "barcelona", "new york", "switzerland", "zürich"])

_BYORD: dict[str, Ordliste] = {}


def _byord() -> dict[str, Ordliste]:
    """Stedsordene for hver by («københavn*», «frederiksberg», «skøyen» …) fra config/byer/."""
    if not _BYORD:
        _BYORD.update({by: Ordliste(med_ascii(les_config(by=by)["sted"]["by"])) for by in BYNAVN})
    return _BYORD


def byer_i(tekst: str | None) -> set[str]:
    """Byene som nevnes: «oslo», «kobenhavn» og/eller «annet»."""
    t = normaliser(tekst)
    funnet = {by for by, ord_ in _byord().items() if ord_.forste_treff(t)}
    return funnet | ({"annet"} if _ANDRE.forste_treff(t) else set())


def forst_nevnt(tekst: str, byer: set[str]) -> str | None:
    """Hvilken av byene som nevnes først i teksten."""
    t = normaliser(tekst)
    plass = {by: min(m.start() for _, mo in _byord()[by].monstre if (m := mo.search(t)))
             for by in byer if _byord().get(by) and _byord()[by].forste_treff(t)}
    return min(plass, key=plass.get) if plass else None


class HubKilde:
    """The Hub for én by (én RSS-feed)."""

    KILDE = KILDE
    navn = "thehub"                # brukes av HOPP_OVER

    def __init__(self, land: str, by: str):
        self.land, self.by = land, by
        self.oppslag = 0

    def hent(self, klient: Klient | None = None) -> list[Annonse]:
        klient = klient or Klient()
        self.oppslag = 0
        annonser = tolk_rss(klient.hent(RSS_URL.format(land=self.land)).content)
        for a in annonser:
            a.sted = self._sted(a)
        tydelig = sum(a.sted == BYNAVN[self.by] for a in annonser)
        uklart = sum(a.sted is None for a in annonser)
        print(f"  RSS ({self.land}): {len(annonser)} stillinger. Tydelig {BYNAVN[self.by]}: {tydelig}, "
              f"tydelig et annet sted: {len(annonser) - tydelig - uklart}, uklart sted: {uklart}")
        return annonser

    def _sted(self, a: Annonse) -> str | None:
        """Byen når den er tydelig i tittelen eller teksten, et annet sted fra tittelen, ellers None."""
        i_tittel = byer_i(a.tittel)
        if i_tittel:
            if i_tittel == {self.by}:
                return BYNAVN[self.by]
            if self.by not in i_tittel:
                return "Utenfor byen (fra tittelen)"
            return None
        return BYNAVN[self.by] if byer_i(a.tekst) == {self.by} else None

    def avklar_sted(self, a: Annonse, klient: Klient, cache) -> str | None:
        """Slår opp stedet i API-et hvis det mangler. Returnerer grunnen hvis stillingen skal ut."""
        if a.sted:
            return None
        svar = cache.hent(a.url, DETALJ_VERSJON)
        if svar is None:
            if self.oppslag >= MAKS_OPPSLAG:
                return "Sted ikke avklart (nok oppslag i denne kjøringen)"
            self.oppslag += 1
            try:
                svar = self._sok(a, klient)
            except Exception as feil:
                print(f"  The Hub: oppslaget feilet ({type(feil).__name__})")
                svar = None
            if svar is None:
                return "Sted ikke avklart (fant ikke stillingen i API-et)"
            cache.lagre(a.url, DETALJ_VERSJON, svar)
        if svar["remote"]:
            # Remote ligger i alle landenes feeder: bare med når byen er nevnt, og bare i den første av dem.
            nevnt = byer_i(f"{a.tittel} {a.tekst}") - {"annet"}
            if forst_nevnt(f"{a.tittel} {a.tekst}", nevnt) != self.by:
                return f"Remote uten at {BYNAVN[self.by]} er stedet"
            a.sted = f"{BYNAVN[self.by]} (remote)"
            return None
        steder = svar["steder"]
        # Den byen vi leter etter, hvis stillingen har flere steder.
        a.sted = next((s for s in steder if self.by in byer_i(s)), None) or ", ".join(steder) or None
        return None if a.sted else "Sted ikke avklart (ikke oppgitt i API-et)"

    def _sok(self, a: Annonse, klient: Klient) -> dict | None:
        """Stillingen i API-et: søk på selskapet, deretter på tittelen. Bare første side, aldri blaing."""
        id_ = a.url.rstrip("/").rsplit("/", 1)[-1]
        for sok in (a.selskap, a.tittel):
            if not sok:
                continue
            data = klient.hent_json(API_URL, params={"countryCode": self.land.upper(), "search": sok})
            for jobb in data.get("docs") or []:
                if jobb.get("id") == id_:
                    steder = [jobb.get("location") or {}, *(jobb.get("extraLocations") or [])]
                    return {"remote": bool(jobb.get("isRemote")),
                            "steder": [navn for s in steder if isinstance(s, dict)
                                       and (navn := s.get("locality") or s.get("address"))]}
        return None


def tolk_rss(xml: bytes) -> list[Annonse]:
    """Leser stillingene fra RSS-feeden (ingen nettkall)."""
    rot = etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True))
    annonser: dict[str, Annonse] = {}
    for i in rot.iterfind(".//item"):
        tittel = re.sub(r"\s+", " ", i.findtext("title") or "").strip()
        url = (i.findtext("link") or "").strip()
        if not tittel or not url:
            continue
        tekst = re.sub(r"<[^>\n]{1,200}>", " ", i.findtext("description") or "")
        tekst = "\n".join(l for linje in tekst.splitlines() if (l := re.sub(r"\s+", " ", linje).strip()))
        frist = finn_frist_i_tekst(tekst)
        annonser.setdefault(url, Annonse(
            tittel=tittel, kilde=KILDE, url=url,
            selskap=re.sub(r"\s+", " ", i.findtext(_DC) or "").strip() or None,
            stillingstype=gjett_type(tittel),
            frist=frist.frist, lopende_frist=frist.lopende,
            oppstart=finn_oppstart(tittel, tekst),
            publisert=_dato(i.findtext("pubDate")), tekst=tekst))
    return list(annonser.values())


def _dato(rfc: str | None) -> str | None:
    """«Fri, 18 Dec 2026 00:30:03 GMT» -> «2026-12-18» (norsk tid)."""
    try:
        return parsedate_to_datetime(rfc).astimezone(OSLO).date().isoformat()
    except (TypeError, ValueError):
        return None


def lag_kilde(by: str) -> HubKilde:
    return HubKilde({"oslo": "no", "kobenhavn": "dk"}[by], by)
