"""Leser stillingsvarsler fra Gmail (IMAP) og tolker dem. Ingen nettkall mot LinkedIn eller FINN.

Sikkerhet og personvern:
- Bare lesetilgang: mappa åpnes med readonly=True (IMAP «EXAMINE»), og innholdet hentes med
  BODY.PEEK, som ikke merker e-posten som lest. Vi sletter, flytter og endrer ingenting.
- Innloggingen kommer fra miljøvariablene GMAIL_USER og GMAIL_APP_PASSWORD (GitHub-hemmeligheter).
  De skrives aldri ut, og feilmeldinger fra innloggingen skrives ikke ut ordrett.
- Vi lagrer ikke e-postinnhold. Bare de ferdige stillingsfeltene (tittel, selskap, sted, lenke)
  og en hash av Message-ID (så vi vet hvilke e-poster som er behandlet).
- Utskriften (som havner i den offentlige Actions-loggen) har bare antall, aldri avsendere,
  emner eller innhold.
"""

import base64
import email
import hashlib
import imaplib
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email import policy
from email.utils import parseaddr
from urllib.parse import parse_qs, unquote, urlparse

from bs4 import BeautifulSoup

IMAP_VERT = "imap.gmail.com"
# Navnet på Gmail-etiketten. IMAP-mappa finnes ved å liste mappene og sammenligne navnene.
ETIKETT = "LINKEDIN / FINN"
DAGER_TILBAKE = 3

LINKEDIN = "linkedin"
FINN = "finn"

# LinkedIn-avsendere som sender jobbvarsler («jobalerts-noreply», «jobs-listings» o.l.).
# Andre LinkedIn-e-poster (meldinger, varsler om profilen) leses ikke.
_LINKEDIN_JOBB = re.compile(r"job", re.I)
# FINN: bare e-poster som ser ut til å handle om jobb (ikke Torget, kvitteringer eller support).
_FINN_JOBB_EMNE = re.compile(r"jobb|stilling|lagret søk|lagrede søk|nye treff|treff i", re.I)
_FINN_IKKE = re.compile(r"saksnummer|vurdering|kvittering|torget|betaling|ordre", re.I)


class EpostFeil(Exception):
    """Innlogging eller lesing feilet. Meldingen er trygg å skrive ut (ingen hemmeligheter)."""


@dataclass
class Stilling:
    """Én stilling fra et varsel: bare feltene vi trenger, ikke noe annet fra e-posten."""
    avsender: str            # «linkedin» eller «finn»
    tittel: str
    selskap: str | None
    sted: str | None
    url: str                 # renset: https://www.linkedin.com/jobs/view/<id> eller https://www.finn.no/job/ad/<id>


@dataclass
class Resultat:
    """Det som ble lest i én kjøring (bare antall og stillinger, ikke e-postene)."""
    lest: dict[str, int] = field(default_factory=lambda: {LINKEDIN: 0, FINN: 0})
    hoppet_over: int = 0          # e-poster i etiketten fra andre avsendere, eller som ikke er jobbvarsler
    allerede_behandlet: int = 0
    stillinger: list[Stilling] = field(default_factory=list)
    nye_hasher: list[str] = field(default_factory=list)
    uten_lenker: dict[str, int] = field(default_factory=lambda: {LINKEDIN: 0, FINN: 0})


# ---------------------------------------------------------------- Hjelpere

def hash_id(message_id: str) -> str:
    """SHA-256 av Message-ID. Selve ID-en lagres aldri."""
    return hashlib.sha256(message_id.strip().encode("utf-8")).hexdigest()


def avsender_type(fra: str, emne: str = "") -> str | None:
    """«linkedin», «finn» eller None (ignoreres) ut fra avsenderens domene og emnet."""
    adresse = parseaddr(fra)[1].lower()
    domene = adresse.rsplit("@", 1)[-1] if "@" in adresse else ""
    lokal = adresse.split("@", 1)[0]
    if domene == "linkedin.com" or domene.endswith(".linkedin.com"):
        return LINKEDIN if _LINKEDIN_JOBB.search(lokal) or _LINKEDIN_JOBB.search(emne) else None
    if domene == "finn.no" or domene.endswith(".finn.no"):
        if _FINN_IKKE.search(emne) or not _FINN_JOBB_EMNE.search(emne):
            return None
        return FINN
    return None


def rens_linkedin(url: str) -> str | None:
    """Alle varianter av en LinkedIn-stillingslenke -> https://www.linkedin.com/jobs/view/<id>."""
    url = unquote(url)
    if m := re.search(r"linkedin\.com/(?:comm/)?jobs/view/(?:[\w%-]*?-)?(\d{6,})", url):
        return f"https://www.linkedin.com/jobs/view/{m[1]}"
    if m := re.search(r"linkedin\.com/.*?[?&]currentJobId=(\d{6,})", url):
        return f"https://www.linkedin.com/jobs/view/{m[1]}"
    return None


def rens_finn(url: str) -> str | None:
    """Alle varianter av en FINN-stillingslenke -> https://www.finn.no/job/ad/<id>.

    Sporingslenker (clicks.inspirasjon.finn.no/…) kan ikke tolkes uten å åpne dem, og de
    åpner vi ikke. Står den egentlige adressen kodet inni lenken, brukes den.
    """
    url = unquote(unquote(url))
    if not re.search(r"finn\.no", url):
        return None
    if m := re.search(r"finn\.no/(?:job|recommerce)?/?(?:[\w-]+/)*ad/(\d{6,})", url):
        return f"https://www.finn.no/job/ad/{m[1]}"
    if m := re.search(r"finn\.no/job/[^?\s]*[?&]finnkode=(\d{6,})", url):
        return f"https://www.finn.no/job/ad/{m[1]}"
    if "finn.no/job" in url and (kode := parse_qs(urlparse(url).query).get("finnkode")):
        if kode[0].isdigit():
            return f"https://www.finn.no/job/ad/{kode[0]}"
    return None


def _linjer(tekst: str) -> list[str]:
    return [re.sub(r"\s+", " ", l).strip() for l in tekst.splitlines()]


def _er_setning(linje: str) -> bool:
    """Lange linjer som slutter med punktum eller kolon er tekst fra e-posten, ikke stillingsfelt."""
    return len(linje) > 40 and linje.endswith((".", ":"))


# ---------------------------------------------------------------- Tolking av LinkedIn

# Linjer i en LinkedIn-blokk som ikke er tittel, selskap eller sted.
_LI_STOY = re.compile(
    r"^(dette firmaet ansetter|this company is actively hiring|\d+ tidligere studiekamerat|"
    r"\d+ (school )?alum|\d+ forbindelse|\d+ connection|søk enkelt|easy apply|enkel søknad|"
    r"promoted$|promotert$|aktivt rekrutterende|actively recruiting|ny$|new$|"
    r"\d+ søkere|\d+ applicants|vis stilling|view job|se alle stillinger|see all jobs|"
    r"søk med cv|apply with (your )?(cv|resume)|søg med cv)",
    re.I)


def tolk_linkedin(tekst: str | None, html: str | None) -> list[Stilling]:
    """Stillingene i et LinkedIn-jobbvarsel. Ren tekst først (den er ryddigst), ellers HTML."""
    funnet = _linkedin_tekst(tekst or "") if tekst else []
    if not funnet and html:
        funnet = _fra_html(html, LINKEDIN, rens_linkedin)
    return _unike(funnet)


def _linkedin_tekst(tekst: str) -> list[Stilling]:
    """Ren tekst: tittel, selskap, sted, …, «Vis stilling: <lenke>», og «-----» mellom stillingene.

    Vi går linje for linje: linjene siden forrige skillelinje (eller forrige stillingslenke)
    hører til stillingen med neste lenke. E-post via IMAP har Windows-linjeskift (\\r\\n),
    så de gjøres om til \\n først.
    """
    stillinger = []
    buffer: list[str] = []
    for raa in tekst.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        linje = re.sub(r"\s+", " ", raa).strip()
        if re.fullmatch(r"-{5,}", linje):
            buffer = []                       # ny blokk
            continue
        lenke = next((l for m in re.finditer(r"https?://\S+", linje) if (l := rens_linkedin(m[0]))), None)
        if lenke is None:
            if "http" not in linje:
                buffer.append(linje)          # tomme linjer tas med: de skiller avsnittene
            continue
        felt = _stillingsavsnitt(buffer)
        buffer = []
        if felt:
            tittel, selskap, sted = (felt + [None])[:3]
            stillinger.append(Stilling(LINKEDIN, tittel, selskap, sted, lenke))
    return stillinger


def _stillingsavsnitt(linjer: list[str]) -> list[str] | None:
    """Tittel, selskap og sted: de første linjene i det første avsnittet med minst to
    brukbare linjer. Innledningen (hele setninger) og tillegg som «2 forbindelser» eller
    «Søk med CV og profil» etter stedet hoppes over."""
    avsnitt: list[list[str]] = [[]]
    for l in linjer:
        if l:
            avsnitt[-1].append(l)
        elif avsnitt[-1]:
            avsnitt.append([])
    for a in avsnitt:
        brukbare = [l for l in a if not _LI_STOY.match(l) and not _er_setning(l) and not l.endswith(":")]
        if len(brukbare) >= 2:
            return brukbare[:3]
    return None


# ---------------------------------------------------------------- Tolking av FINN

def tolk_finn(tekst: str | None, html: str | None) -> list[Stilling]:
    """Stillingene i et FINN-varsel (lagret søk). HTML først (lenkene står der), ellers ren tekst."""
    funnet = _fra_html(html, FINN, rens_finn) if html else []
    if not funnet and tekst:
        funnet = _finn_tekst(tekst)
    return _unike(funnet)


def _finn_tekst(tekst: str) -> list[Stilling]:
    """Ren tekst: linjene før hver stillingslenke er tittel, selskap og sted."""
    stillinger = []
    linjer = tekst.replace("\r\n", "\n").splitlines()
    forrige_slutt = 0
    for i, linje in enumerate(linjer):
        for m in re.finditer(r"https?://\S+", linje):
            if not (lenke := rens_finn(m[0].strip("()<>"))):
                continue
            foran = _linjer("\n".join(linjer[forrige_slutt:i]) + "\n" + linje[: m.start()])
            # Linjer som bare er «(» fra lenken o.l., tas bort; resten står som de er.
            innhold = [l for l in foran if l.strip("()[]<>* -")][-3:]
            forrige_slutt = i + 1
            if innhold:
                stillinger.append(_fra_linjer(FINN, innhold, lenke))
    return stillinger


# ---------------------------------------------------------------- Felles HTML-tolking

def _fra_html(html: str, avsender: str, rens) -> list[Stilling]:
    """Finner stillingslenkene i HTML-en og leser tittel, selskap og sted fra kortet rundt lenken.

    Kortet er den minste blokken rundt lenken som ikke også inneholder en annen stilling.
    """
    suppe = BeautifulSoup(html, "lxml")
    lenker: dict[str, list] = {}
    for a in suppe.find_all("a", href=True):
        if url := rens(a["href"]):
            lenker.setdefault(url, []).append(a)
    stillinger = []
    for url, a_er in lenker.items():
        kort = a_er[0]
        while kort.parent is not None and kort.parent.name not in ("body", "html", "[document]"):
            forelder = kort.parent
            andre = {rens(x["href"]) for x in forelder.find_all("a", href=True)} - {None, url}
            if andre:
                break
            kort = forelder
        linjer = [l for l in _linjer(kort.get_text("\n")) if l and not _LI_STOY.match(l)]
        # Teksten i selve lenken er ofte tittelen.
        lenketekst = next((t for a in a_er if (t := re.sub(r"\s+", " ", a.get_text(" ")).strip())
                           and not _LI_STOY.match(t)), None)
        if lenketekst and lenketekst in linjer:
            linjer.remove(lenketekst)
            linjer.insert(0, lenketekst)
        if linjer:
            stillinger.append(_fra_linjer(avsender, linjer[:3], url))
    return stillinger


def _fra_linjer(avsender: str, linjer: list[str], url: str) -> Stilling:
    """[tittel, selskap, sted] – men FINN skriver av og til «Selskap · Sted» på én linje."""
    tittel = linjer[0]
    resten = linjer[1:]
    if len(resten) == 1 and re.search(r"\s[·•|]\s", resten[0]):
        resten = [d.strip() for d in re.split(r"\s[·•|]\s", resten[0], maxsplit=1)]
    selskap = resten[0] if resten else None
    sted = resten[1] if len(resten) > 1 else None
    return Stilling(avsender, tittel, selskap, sted, url)


def _unike(stillinger: list[Stilling]) -> list[Stilling]:
    sett, ut = set(), []
    for s in stillinger:
        if s.url not in sett and s.tittel:
            sett.add(s.url)
            ut.append(s)
    return ut


def tolk_melding(melding: email.message.EmailMessage, avsender: str) -> list[Stilling]:
    """Stillingene i én e-post (allerede sortert på avsender)."""
    tekst = html = None
    for del_ in melding.walk():
        if del_.get_content_maintype() == "multipart" or del_.get_filename():
            continue
        try:
            innhold = del_.get_content()
        except (LookupError, ValueError):
            continue
        if del_.get_content_type() == "text/plain" and tekst is None:
            tekst = innhold
        elif del_.get_content_type() == "text/html" and html is None:
            html = innhold
    return tolk_linkedin(tekst, html) if avsender == LINKEDIN else tolk_finn(tekst, html)


# ---------------------------------------------------------------- IMAP

def _dekod_mappenavn(navn: str) -> str:
    """IMAP bruker «modified UTF-7» for æøå o.l. i mappenavn: «&AOY-» -> «æ»."""
    def bytt(m: re.Match) -> str:
        kode = m[1]
        if not kode:
            return "&"
        b64 = kode.replace(",", "/") + "=" * (-len(kode) % 4)
        return base64.b64decode(b64).decode("utf-16-be")
    return re.sub(r"&([A-Za-z0-9+,]*)-", bytt, navn)


def _sammenlign(navn: str) -> str:
    """«LINKEDIN / FINN», «Linkedin/Finn» og «[Gmail]/…» sammenlignes uten store bokstaver og mellomrom."""
    return re.sub(r"\s+", "", navn).lower()


def finn_mappe(imap: imaplib.IMAP4, etikett: str = ETIKETT) -> str:
    """Det nøyaktige IMAP-navnet til etiketten (fra LIST). Skriver bare ut navnet som ble valgt."""
    status, data = imap.list()
    if status != "OK":
        raise EpostFeil("Kunne ikke liste mappene")
    onsket = _sammenlign(etikett)
    for rad in data or []:
        if not isinstance(rad, bytes):
            continue
        # Formatet er: (\Flagg) "/" "Mappenavn"  – navnet kan også stå uten anførselstegn.
        m = re.match(rb'\((?P<flagg>[^)]*)\)\s+(?:"[^"]*"|NIL)\s+(?P<navn>.+)$', rad)
        if not m:
            continue
        raa = m["navn"].decode("ascii", "replace").strip()
        if raa.startswith('"') and raa.endswith('"'):
            raa = raa[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        if b"\\Noselect" in m["flagg"]:
            continue
        if _sammenlign(_dekod_mappenavn(raa)) == onsket:
            return raa
    raise EpostFeil(f"Fant ikke etiketten «{etikett}» blant IMAP-mappene")


def _sitat(mappe: str) -> str:
    return '"' + mappe.replace("\\", "\\\\").replace('"', '\\"') + '"'


def les_varsler(naa: datetime, behandlet: set[str], bruker: str | None = None,
                passord: str | None = None, dager: int = DAGER_TILBAKE) -> Resultat:
    """Logger inn, leser e-postene fra de siste `dager` dagene i etiketten og tolker jobbvarslene.

    E-poster som allerede er behandlet (hash av Message-ID i `behandlet`), hoppes over.
    Kaster EpostFeil hvis hemmelighetene mangler eller innloggingen feiler.
    """
    bruker = bruker if bruker is not None else os.environ.get("GMAIL_USER", "")
    passord = passord if passord is not None else os.environ.get("GMAIL_APP_PASSWORD", "")
    if not bruker or not passord:
        raise EpostFeil("GMAIL_USER eller GMAIL_APP_PASSWORD mangler")
    try:
        imap = imaplib.IMAP4_SSL(IMAP_VERT, timeout=30)
    except OSError as feil:
        raise EpostFeil(f"Fikk ikke kontakt med {IMAP_VERT} ({type(feil).__name__})") from None
    try:
        try:
            imap.login(bruker, passord.replace(" ", ""))   # app-passord vises ofte med mellomrom
        except imaplib.IMAP4.error:
            # Selve feilmeldingen fra Gmail skrives ikke ut (den kan inneholde brukernavnet).
            raise EpostFeil("Innloggingen til Gmail feilet") from None
        mappe = finn_mappe(imap)
        print(f"  IMAP-mappe: {_dekod_mappenavn(mappe)}")
        return _les_mappe(imap, mappe, naa, behandlet, dager)
    finally:
        try:
            imap.logout()
        except Exception:
            pass


def _les_mappe(imap: imaplib.IMAP4, mappe: str, naa: datetime, behandlet: set[str], dager: int) -> Resultat:
    status, _ = imap.select(_sitat(mappe), readonly=True)       # readonly = bare lesetilgang
    if status != "OK":
        raise EpostFeil("Kunne ikke åpne mappa")
    # Engelske månedsnavn kreves av IMAP; strftime kan gi norske på en norsk maskin.
    siden = _engelsk_dato(naa - timedelta(days=dager))
    status, data = imap.search(None, "SINCE", siden)
    if status != "OK":
        raise EpostFeil("Søket i mappa feilet")
    numre = (data[0] or b"").split()
    res = Resultat()
    for nr in numre:
        # Først bare hodene vi trenger for å sortere (PEEK = ikke merk som lest).
        status, svar = imap.fetch(nr, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID)])")
        if status != "OK" or not svar or not isinstance(svar[0], tuple):
            continue
        hode = email.message_from_bytes(svar[0][1], policy=policy.default)
        type_ = avsender_type(str(hode.get("From", "")), str(hode.get("Subject", "")))
        if type_ is None:
            res.hoppet_over += 1          # andre avsendere og andre e-poster: leses ikke videre
            continue
        mid = str(hode.get("Message-ID", "")).strip() or f"{mappe}:{nr.decode()}"
        h = hash_id(mid)
        if h in behandlet:
            res.allerede_behandlet += 1
            continue
        status, svar = imap.fetch(nr, "(BODY.PEEK[])")
        if status != "OK" or not svar or not isinstance(svar[0], tuple):
            continue
        melding = email.message_from_bytes(svar[0][1], policy=policy.default)
        res.lest[type_] += 1
        stillinger = tolk_melding(melding, type_)
        if not stillinger:
            res.uten_lenker[type_] += 1
        res.stillinger += stillinger
        res.nye_hasher.append(h)
    return res


def _engelsk_dato(d: datetime) -> str:
    maaneder = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return f"{d.day:02d}-{maaneder[d.month - 1]}-{d.year}"
