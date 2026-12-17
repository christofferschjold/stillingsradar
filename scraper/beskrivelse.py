"""Kort beskrivelse av stillingen (til varselet på mobilen), hentet fra annonseteksten.

Det brukes ingen AI: vi finner avsnittet om arbeidsoppgaver og tar med hele setninger
til det er fullt. Beskrivelsen ligger åpent på nettet, så setninger som kan inneholde
navn eller kontaktopplysninger, droppes helt. Ved tvil skal setningen ut.
"""

import re

from scraper.modell import Annonse
from scraper.tekst import masker_kontakt

MAKS_TEGN = 300
# Er avsnittet kortere enn dette, prøves neste (ofte bare et bruddstykke som «En som»).
MIN_TEGN = 40

# Internship Norge kutter beskrivelsen etter 600 tegn, ofte midt i et ord.
KUTTET_LENGDE = range(597, 601)

# Linjer kildene våre legger til i annonseteksten for filtreringen (ikke en del av annonsen).
_METADATA = re.compile(r"^(bransje|stillingstittel|yrke|omfang):", re.I)

# Overskrifter over avsnittet om arbeidsoppgaver.
_OPPGAVER = re.compile(
    r"arbejdsopgave|dine opgaver|ansvarsområder|arbeidsoppgave|hovedoppgave|(dine|viktigste|ansvar og) oppgaver|ansvarsområde|"
    r"(skal du|du skal) gjøre|(vil|skal|kan|får) (du )?(få )?jobbe med|"
    r"responsibilities|what you.ll do|what you will do|your tasks|key tasks", re.I)
# «Om stillingen» er nest best: ofte litt innledning før oppgavene.
_OM_STILLINGEN = re.compile(r"^\W*(litt )?om (stillingen|rollen|jobben|internshipet)|^\W*about the (role|job|position|internship)", re.I)
# Overskrifter som avslutter avsnittet.
_NESTE_DEL = re.compile(
    r"kvalifikasjon|^\W*(krav|utdanning|erfaring|språk|om oss|lønn|kontakt|søknad|spørsmål)|egenskaper|personlig|"
    r"(vi|kan) tilby|vi (ser|søker|leter|håper)|hvem (er|ser|vi)|hvorfor|om (bedriften|selskapet|arbeidsgiver)|"
    r"(passer|trives)|^\W*(du|vi tror du) (er|har|bør)|requirements|qualifications|we offer|"
    r"about (us|you)|who you are|who we|why |what you.ll bring|how to apply|what we", re.I)
# I løpende tekst uten overskrifter: setninger som forteller hva man skal gjøre.
_OM_ARBEIDET = re.compile(
    r"\bdu (får|vil|skal|bliver|kommer til (å|at))\b|\bopgave|\b(vil|får|skal) du\b|oppgave|\bbistå|jobbe med|som (summer )?intern\b|"
    r"you will|you.ll|responsib|\btasks\b", re.I)

# Setninger med dette handler om kontakt eller nevner en person.
_KONTAKT = re.compile(
    r"kontakt(e|er|person)?\b|fjernet\]|spørsmål (om|til|vedr)|\btlf|telefon|\bmobil\b|e-?post|\bmail|@|https?:|www\.|"
    r"spørgsmål|\bsend din ansøgning|jeg hedder|mit navn|jeg heter|mitt navn|my name|\bcontact|questions|\bring\b|\bhilsen\b|regards|send (din )?søknad", re.I)

# Ord med stor forbokstav som ikke er personnavn, selv om de står etter hverandre.
_IKKE_NAVN = set("""
    summer winter spring autumn internship internships intern interns trainee graduate program programme school
    business development analyst associate consultant consulting manager advisory audit tax finance financial
    corporate investment banking private equity asset management markets capital group data science analytics
    digital supply chain customer service power platform microsoft office excel google teams
    oslo norge norway norges norsk norske nordic europe bydel kommune nav statens
    januar februar mars april mai juni juli august september oktober november desember
    january february march may june july october december monday friday
    as asa ab sa kf sf the and our we you your this in at as for with to of i vi du som hos har vil er
    københavn danmark danmarks dansk danske styrelsen ministeriet januar marts maj du dit dine vores til en et er hos
    med på for til fra og av om ved din ditt dine vår våre vårt den det de dette her hver når hva
""".split())
_STORT_ORD = r"[^\W\d_a-zæøå][^\W\d_]*(?:['’\-][^\W\d_]+)*"
# To eller flere store ord etter hverandre, ev. med initial («Kari B. Li») eller «van»/«de» mellom.
_STORE_ORD = re.compile(rf"(?<!\w){_STORT_ORD}(?:\.?\s+(?:(?:van|von|de|da|der|den|al|el|bin)\s+)*{_STORT_ORD})+")
_SELSKAP_ETTER = re.compile(r"\s+(AS|ASA|A/S|AB|SA|KF|SF|Ltd|LLP|GmbH|Inc)\b")


def kort_beskrivelse(a: Annonse, maks: int = MAKS_TEGN) -> str:
    """Maks `maks` tegn om hva stillingen går ut på, eller "" hvis vi ikke har noen tekst."""
    linjer = _linjer(masker_kontakt(a.tekst or ""))
    kjente = {o.lower() for o in re.findall(r"[^\W\d_]+", f"{a.selskap or ''} {a.tittel} {a.sted or ''}")}
    # Prøv det beste avsnittet først. Er det for kort (eller alt ble droppet), prøves neste.
    beste = ""
    for deler in (_avsnitt(linjer, _OPPGAVER), _avsnitt(linjer, _OM_STILLINGEN),
                  _fra_arbeidet(linjer), linjer):
        setninger = [s for linje in deler for s in _setninger(linje)
                     if not _er_overskrift(s) and not _KONTAKT.search(s) and not _har_navn(s, kjente)]
        tekst = _sett_sammen(setninger, maks)
        if len(tekst) >= MIN_TEGN:
            return tekst
        beste = max(beste, tekst, key=len)
    return beste


def _linjer(tekst: str) -> list[str]:
    """Deler i linjer, og limer sammen setninger som ble delt av fet skrift og lenker i HTML-en."""
    ut: list[str] = []
    tekst = "\n".join(l for l in tekst.splitlines() if not _METADATA.match(l.strip()))
    if len(tekst) in KUTTET_LENGDE and tekst[-1] not in ".!?…":
        tekst = re.sub(r"\s*\S*$", " …", tekst, count=1)                         # «skal du bidra t» -> «skal du bidra …»
    for linje in tekst.splitlines():
        linje = re.sub(r"\s+", " ", linje).strip()
        if not linje:
            continue
        if ut and re.match(r"[.,:;!?)]", linje):                        # «. Du får …»
            ut[-1] += linje
        elif ut and linje[0].islower() and len(ut[-1]) > 60 and ut[-1][-1] not in ".:;!?":
            ut[-1] += " " + linje                                         # «… bygg som» + «holder byen i gang»
        else:
            ut.append(linje)
    # Fjern kulepunkter og emojier først i linja.
    return [r for l in ut if (r := re.sub(r"^[^\w«\"(\[]+", "", l))]


def _er_overskrift(linje: str) -> bool:
    """Korte linjer uten punktum som «Arbeidsoppgaver» eller «Kvalifikasjoner:»."""
    return (len(linje) <= 40 and linje[-1:] not in (".", "!")
            and any(m.search(linje) for m in (_OPPGAVER, _OM_STILLINGEN, _NESTE_DEL)))


def _avsnitt(linjer: list[str], overskrift: re.Pattern) -> list[str]:
    """Linjene under den første overskriften som passer, fram til neste del av annonsen."""
    for i, linje in enumerate(linjer):
        if len(linje) > 70 or linje.endswith(".") or not overskrift.search(linje):
            continue
        deler = []
        for neste in linjer[i + 1:]:
            if len(neste) <= 70 and not neste.endswith(".") and _NESTE_DEL.search(neste):
                break
            deler.append(neste)
        if deler:
            return deler
    return []


def _fra_arbeidet(linjer: list[str]) -> list[str]:
    """Løpende tekst fra den første setningen som forteller hva man skal gjøre."""
    setninger = [s for linje in linjer for s in _setninger(linje) if not s.endswith("?")]
    for i, s in enumerate(setninger):
        if len(s) > 40 and _OM_ARBEIDET.search(s):
            return setninger[i:]
    return []


def _setninger(linje: str) -> list[str]:
    # Del etter . ! ? når neste ord har stor bokstav, men ikke etter en initial («Kari B. Li»).
    return re.split(r"(?<=[.!?])(?<!\b[A-ZÆØÅ]\.)\s+(?=[^\W\d_a-zæøå])", linje)


def _har_navn(setning: str, kjente: set[str]) -> bool:
    """True hvis to ukjente ord med stor forbokstav står etter hverandre («Kari Nordmann»).

    Ord fra selskapet, tittelen og stedet regnes som kjente. Det samme gjør navn
    fulgt av en selskapsform («Halfdan Nitter AS»).
    """
    for m in _STORE_ORD.finditer(setning):
        if re.search(r"\s(AS|ASA|AB|SA|KF|SF|LLP)$", m[0]) or _SELSKAP_ETTER.match(setning, m.end()):
            continue
        ukjente = [o for o in re.findall(_STORT_ORD, m[0])
                   if o.lower() not in _IKKE_NAVN and o.lower() not in kjente]
        if len(ukjente) >= 2:
            return True
    return False


def _sett_sammen(setninger: list[str], maks: int) -> str:
    """Legger til hele setninger så lenge det er plass. Punktlister skilles med semikolon."""
    tekst = ""
    for s in setninger:
        s = s.strip(" ;,")
        if not s:
            continue
        skille = "" if not tekst else " " if tekst[-1] in ".!?:" else "; "
        if len(tekst) + len(skille) + len(s) > maks:
            if len(tekst) < maks // 3:           # for lite til å stå alene: ta med starten av setningen
                plass = maks - len(tekst) - len(skille) - 2
                tekst += skille + s[:plass].rsplit(" ", 1)[0].rstrip(" ,;:–-") + " …"
            break
        tekst += skille + s
    return tekst.rstrip(" :;")
