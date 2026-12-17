"""Behandling av den ferdige lista: dedup, id, «først sett» og sortering."""

import hashlib
import re
from datetime import datetime, timedelta

from scraper.datoer import frist_tidspunkt, naa_oslo
from scraper.modell import Annonse
from scraper.tekst import normaliser

# Frister nærmere enn dette havner øverst, før «Søk snarest».
HASTER = timedelta(days=7)
# En id som ikke er sett på så lenge, glemmes i forst_sett-historikken.
HUSK_FORST_SETT = timedelta(days=30)

# Selskapsformer som ikke skal skille «BDO AS» fra «BDO» (norske, svenske, danske og engelske).
# «a/s» står før «as», så hele «A/S» fjernes og ikke bare «a».
_SELSKAPSFORMER = re.compile(
    r"(?<!\w)(a/s|as|asa|ab|aps|nuf|ans|da|sa|sf|kf|ltd|limited|plc|gmbh|inc|llc)(?!\w)")
# Feltene som teller når vi velger hvilken av to like annonser vi beholder.
_INFOFELT = ("selskap", "stillingstype", "sted", "oppstart", "omrade")


# ---------------------------------------------------------------- Nøkkel og id

def _rens(tekst: str | None) -> str:
    """Små bokstaver, bare bokstaver/tall og enkle mellomrom.

    Alle tegn som ikke er bokstaver eller tall (bindestreker «-», «–», «—», kolon,
    parenteser, utropstegn …) blir mellomrom, så «Jan-Apr» og «jan–apr» blir like.
    """
    return re.sub(r"\s+", " ", re.sub(r"[^\w]+", " ", normaliser(tekst))).strip()


def lag_nokkel(a: Annonse) -> str:
    """Nøkkelen to annonser må ha felles for å regnes som duplikater.

    «SiMi Consulting AS» + «SiMi Consulting As søker Analytiker»
    -> «simi consulting|analytiker».
    Uten selskap brukes URL-en, så generiske titler ikke slås sammen.
    """
    selskap = _rens(_SELSKAPSFORMER.sub(" ", normaliser(a.selskap)))
    if not selskap:
        return f"url|{a.url}"
    tittel = _rens(a.tittel)
    # Fjern «<selskap> [AS] søker» først i tittelen: «EY søker interns» -> «interns».
    if tittel.startswith(selskap + " "):
        tittel = tittel[len(selskap) + 1:]
        tittel = re.sub(rf"^{_SELSKAPSFORMER.pattern}\s+", "", tittel)   # «as søker …» -> «søker …»
    tittel = re.sub(r"^søker\s+", "", tittel)
    return f"{selskap}|{tittel}"


def lag_id(nokkel: str) -> str:
    """Kort, stabil id: de første 12 tegnene av SHA-1-hashen av nøkkelen."""
    return hashlib.sha1(nokkel.encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------- Dedup

def _utfylt(a: Annonse) -> int:
    """Hvor mange informasjonsfelt annonsen har (frist eller løpende teller som ett)."""
    return (sum(getattr(a, f) is not None for f in _INFOFELT)
            + (a.frist is not None or a.lopende_frist) + bool(a.tekst))


def dedup(annonser: list[Annonse]) -> tuple[list[Annonse], list[tuple[Annonse, Annonse]]]:
    """Slår sammen annonser med samme nøkkel og setter id på alle.

    Returnerer (unike annonser, [(beholdt, fjernet), ...]).
    Den med flest utfylte felt beholdes; ved likhet den som kom først
    (kildene kjøres i fast rekkefølge, så resultatet er stabilt).
    Felt som mangler i den beholdte, fylles fra duplikatene.
    """
    grupper: dict[str, list[Annonse]] = {}
    for a in annonser:
        grupper.setdefault(lag_nokkel(a), []).append(a)

    unike, fjernet = [], []
    for nokkel, gruppe in grupper.items():
        # max() gir den første av de like store, siden lista er i kilderekkefølge.
        # Stillinger fra e-postvarslene viker for samme annonse fra en vanlig kilde (NAV, Jobindex …).
        beholdt = max(gruppe, key=lambda a: (not a.kilde.endswith("(e-postvarsel)"), _utfylt(a)))
        for annen in gruppe:
            if annen is beholdt:
                continue
            _fyll_hull(beholdt, annen)
            fjernet.append((beholdt, annen))
        beholdt.id = lag_id(nokkel)
        unike.append(beholdt)
    return unike, fjernet


def _fyll_hull(beholdt: Annonse, annen: Annonse) -> None:
    # «Sjekk krav»-grunner fra alle versjonene tas med (i rekkefølge, uten dubletter).
    for grunn in annen.sjekk_krav_grunner:
        if grunn not in beholdt.sjekk_krav_grunner:
            beholdt.sjekk_krav_grunner.append(grunn)
    beholdt.sjekk_krav = bool(beholdt.sjekk_krav_grunner) or beholdt.sjekk_krav or annen.sjekk_krav
    for felt in _INFOFELT:
        if getattr(beholdt, felt) is None and getattr(annen, felt) is not None:
            setattr(beholdt, felt, getattr(annen, felt))
    beholdt.tekst = beholdt.tekst or annen.tekst          # til kort_beskrivelse
    if beholdt.frist is None and not beholdt.lopende_frist:
        beholdt.frist, beholdt.lopende_frist = annen.frist, annen.lopende_frist


# ---------------------------------------------------------------- Først sett

def sett_forst_sett(annonser: list[Annonse], historikk: dict, naa: datetime) -> dict:
    """Setter forst_sett fra historikken (nye id-er får «nå») og returnerer ny historikk.

    historikk: {id: {"forst_sett": ISO, "sist_sett": ISO}}
    """
    naa_iso = naa.isoformat(timespec="seconds")
    ny = {i: rad for i, rad in historikk.items()
          if datetime.fromisoformat(rad["sist_sett"]) >= naa - HUSK_FORST_SETT}
    for a in annonser:
        rad = ny.setdefault(a.id, {"forst_sett": naa_iso})
        rad["sist_sett"] = naa_iso
        a.forst_sett = rad["forst_sett"]
    return ny


# ---------------------------------------------------------------- Sortering

def sorteringsnokkel(a: Annonse, naa: datetime) -> tuple:
    """Python sorterer tupler felt for felt: først gruppe, så tidspunkt, så relevans.

    Gruppe 0: fast frist innen 7 dager, tidligste først
    Gruppe 1: løpende frist («Søk snarest»)
    Gruppe 2: resten med fast frist, tidligste først (uten klokkeslett = kl. 23:59)
    Gruppe 3: ingen frist oppgitt
    -a.relevans gjør at høyest relevans kommer først ved lik frist (og innen gruppe 1 og 3).
    """
    if a.lopende_frist:
        return (1, 0.0, -a.relevans)
    tidspunkt = frist_tidspunkt(a.frist)
    if tidspunkt is None:
        return (3, 0.0, -a.relevans)
    gruppe = 0 if tidspunkt - naa <= HASTER else 2
    return (gruppe, tidspunkt.timestamp(), -a.relevans)


def sorter(annonser: list[Annonse], naa: datetime | None = None) -> list[Annonse]:
    naa = naa or naa_oslo()
    # lambda lager en liten funksjon på stedet, så nøkkelen får vite hva «nå» er.
    return sorted(annonser, key=lambda a: sorteringsnokkel(a, naa))
