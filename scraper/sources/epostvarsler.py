"""Kilde: stillingsvarslene mine fra Gmail (LinkedIn og FINN), med detaljer fra andre steder.

Løpet:
1. Les e-postene fra de siste dagene i Gmail-etiketten (scraper/epost.py, bare lesetilgang).
   Behandlede e-poster huskes med en hash av Message-ID, så hver e-post tolkes én gang.
2. Hver stilling (tittel, selskap, sted, renset lenke) lagres i data/epostvarsler.json og
   sorteres til Oslo eller København etter stedet. Andre steder droppes (står i rapporten).
3. For hver by lages to kilder: «LinkedIn (e-postvarsel)» og «FINN (e-postvarsel)».
   main.py kaller behandle() for hver stilling i stedet for de vanlige reglene:
   - tittelen sjekkes mot «alltid ut» (filtrering.vurder_epost),
   - detaljene (frist, oppstart, beskrivelse) slås opp: NAV (Oslo) eller Jobindex fra samme
     kjøring (København), ellers arbeidsgiverens egen stillingsliste (scraper/arbeidsgiver.py),
   - til slutt resten av reglene for e-poststillinger.

Vi åpner aldri LinkedIn- eller FINN-sidene (begge forbyr automatisk innhenting).
Detaljer som ikke ble funnet, prøves på nytt etter NYTT_FORSOK, og bare for så mange nye
selskaper per kjøring som MAKS_NYE_OPPSLAG.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path

from scraper import epost
from scraper.arbeidsgiver import Arbeidsgiveroppslag, samme_stilling, selskap_likt, selskapsnokkel, tittel_lik
from scraper.datoer import er_utlopt, frist_tidspunkt, parse_frist
from scraper.filtrering import anvend, epost_ut, les_config, med_ascii, vurder_epost
from scraper.modell import Annonse
from scraper.nett import Klient
from scraper.tekst import Ordliste, masker_kontakt, normaliser
from scraper.tolking import finn_oppstart
from scraper.sources import jobindex, nav

ROT = Path(__file__).resolve().parent.parent.parent
LAGER_STI = ROT / "data" / "epostvarsler.json"

KILDE_LINKEDIN = "LinkedIn (e-postvarsel)"
KILDE_FINN = "FINN (e-postvarsel)"
KILDENAVN = {epost.LINKEDIN: KILDE_LINKEDIN, epost.FINN: KILDE_FINN}
DETALJKILDE_NAV = "NAV / arbeidsplassen.no"
DETALJKILDE_JOBINDEX = "Jobindex"
DETALJKILDE_ARBEIDSGIVER = "Arbeidsgiverens nettside"

HUSK_EPOST = timedelta(days=14)        # så lenge hashen av en behandlet e-post huskes
HUSK_UTEN_FRIST = timedelta(days=30)   # stillinger uten frist: så lenge etter siste varsel
NYTT_FORSOK = timedelta(days=7)        # ikke funnet hos arbeidsgiveren: prøv igjen etter så lenge
MAKS_NYE_OPPSLAG = 12                  # oppslag hos arbeidsgivere per kjøring (høflighet og tid)
MAKS_TEKST = 4000

# Stedsord som bare sier landet, ikke byen. «Norge» alene -> Oslo, men med «Sjekk krav».
_BARE_LAND = {"oslo": Ordliste(["norge", "norway"]), "kobenhavn": Ordliste(["danmark", "denmark"])}
_GENERELLE = Ordliste(["norge", "norway", "danmark", "denmark", "hele norge", "hele danmark", "flere byer",
                       "flere steder", "flere lokationer", "multiple cities", "multiple locations",
                       "remote", "hybrid", "on-site", "eksternt",
                       # Bare regionen (LinkedIn skriver f.eks. «Midtjylland, Danmark» for København).
                       "midtjylland", "hovedstaden", "region hovedstaden", "sjælland", "syddanmark",
                       "nordjylland", "akershus", "viken", "østlandet"])


# ---------------------------------------------------------------- Sortering til by

_STEDSORD: dict[str, tuple[Ordliste, Ordliste]] | None = None


def _stedsord() -> dict[str, tuple[Ordliste, Ordliste]]:
    """Stedsordene fra config/byer/<by>.yaml: (i byen, i nærheten). Landord og «remote» er ikke med."""
    global _STEDSORD
    if _STEDSORD is None:
        _STEDSORD = {}
        for by in ("oslo", "kobenhavn"):
            sted = les_config(by=by)["sted"]
            naer = [o for o in sted["usikker"] if not _GENERELLE.forste_treff(normaliser(str(o)))]
            _STEDSORD[by] = (Ordliste(med_ascii(sted["by"])), Ordliste(med_ascii(naer)))
    return _STEDSORD


def by_for_sted(sted: str | None) -> str | None:
    """«København, Midtjylland, Danmark» -> «kobenhavn». «Bærum, Akershus, Norge» -> «oslo».

    LinkedIn skriver «By, Region, Land», og regionen er ofte feil («Midtjylland» for København).
    Derfor ser vi først på den første delen (byen), så på hele teksten.
    Bare landet («Norge», «Danmark») -> byen i det landet. Ukjent sted eller utenfor -> None.
    """
    if not sted:
        return None
    deler = [normaliser(d) for d in sted.split(",") if d.strip()]
    ord_ = _stedsord()
    for tekst in (deler[0], normaliser(sted)):
        for by, (i_byen, naer) in ord_.items():
            if i_byen.forste_treff(tekst) or naer.forste_treff(deler[0]):
                return by
    # Bare land (og ev. «remote»): «Norge», «Danmark», «Danmark (Remote)».
    if all(_GENERELLE.forste_treff(d) for d in deler):
        for by, land in _BARE_LAND.items():
            if land.forste_treff(normaliser(sted)):
                return by
    return None


# ---------------------------------------------------------------- Lageret (data/epostvarsler.json)

def les_lager(sti: Path = LAGER_STI) -> dict:
    """{"behandlet": {hash: dato}, "stillinger": {url: {...}}}. Ingen e-postinnhold, bare stillingsfelt."""
    if sti.exists():
        return json.loads(sti.read_text(encoding="utf-8"))
    return {"behandlet": {}, "stillinger": {}}


def skriv_lager(lager: dict, sti: Path = LAGER_STI) -> None:
    sti.parent.mkdir(parents=True, exist_ok=True)
    sti.write_text(json.dumps(lager, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


def legg_til(lager: dict, stillinger: list[epost.Stilling], naa: datetime) -> int:
    """Legger nye stillinger i lageret (eller oppdaterer «sist i varsel»). Returnerer antall nye."""
    nye = 0
    tid = naa.isoformat(timespec="seconds")
    for s in stillinger:
        rad = lager["stillinger"].get(s.url)
        if rad is None:
            nye += 1
            lager["stillinger"][s.url] = {
                "kilde": s.avsender, "tittel": s.tittel, "selskap": s.selskap, "sted": s.sted,
                "by": by_for_sted(s.sted), "mottatt": tid, "sist_i_varsel": tid,
                "detaljer": None, "sist_sjekket": None, "oppslag": None,
            }
        else:
            rad["sist_i_varsel"] = tid
    return nye


def rydd(lager: dict, naa: datetime) -> None:
    """Glemmer gamle e-posthasher og stillinger: utløpt frist, eller ingen frist og ikke sett på 30 dager."""
    grense_epost = (naa - HUSK_EPOST).date().isoformat()
    lager["behandlet"] = {h: d for h, d in lager["behandlet"].items() if d >= grense_epost}

    def beholdes(rad: dict) -> bool:
        d = rad.get("detaljer") or {}
        if d.get("frist"):
            return not er_utlopt(d["frist"], naa)
        return datetime.fromisoformat(rad["sist_i_varsel"]) >= naa - HUSK_UTEN_FRIST
    lager["stillinger"] = {u: r for u, r in lager["stillinger"].items() if beholdes(r)}


# ---------------------------------------------------------------- Én kjøring (felles for alle byene)

class Kjoring:
    """Leser e-postene én gang per kjøring og deler resultatet mellom kildene for begge byene."""

    def __init__(self, naa: datetime | None = None, sti: Path = LAGER_STI, les=None):
        self.naa = naa
        self.sti = sti
        self.les = les or epost.les_varsler      # testene sender inn en falsk leser
        self.lager: dict | None = None
        self.status = "ok"
        self.melding = ""
        self.resultat: epost.Resultat | None = None
        self.oppslag: Arbeidsgiveroppslag | None = None
        self.nye_oppslag = 0
        self.statistikk = {"nav": 0, "jobindex": 0, "arbeidsgiver": 0, "ikke_funnet": 0, "fra_for": 0}
        self.uten_karriereside: set[str] = set()

    def start(self, naa: datetime) -> dict:
        """Første kilde som kalles, leser e-postene. De neste bruker samme lager."""
        if self.lager is not None:
            return self.lager
        self.naa = self.naa or naa
        self.lager = les_lager(self.sti)
        try:
            res = self.les(self.naa, set(self.lager["behandlet"]))
        except epost.EpostFeil as feil:
            # Mangler hemmelighetene eller feiler innloggingen: hopp over e-postene, men bruk
            # stillingene vi allerede har (resten av kjøringen går som vanlig).
            self.status, self.melding = "hoppet over", str(feil)
            print(f"  ADVARSEL: e-postvarslene hoppes over: {feil}")
        else:
            self.resultat = res
            nye = legg_til(self.lager, res.stillinger, self.naa)
            dato = self.naa.date().isoformat()
            for h in res.nye_hasher:
                self.lager["behandlet"][h] = dato
            li = sum(s.avsender == epost.LINKEDIN for s in res.stillinger)
            fi = sum(s.avsender == epost.FINN for s in res.stillinger)
            print(f"  E-poster lest: LinkedIn {res.lest[epost.LINKEDIN]}, FINN {res.lest[epost.FINN]} "
                  f"(allerede behandlet: {res.allerede_behandlet}, andre e-poster i etiketten: {res.hoppet_over})")
            if any(res.uten_lenker.values()):
                print(f"  E-poster uten stillingslenker: LinkedIn {res.uten_lenker[epost.LINKEDIN]}, "
                      f"FINN {res.uten_lenker[epost.FINN]}")
            print(f"  Stillinger i e-postene: LinkedIn {li}, FINN {fi} ({nye} nye)")
        # Stillinger uten by prøves på nytt, i tilfelle stedsreglene er utvidet siden sist.
        for rad in self.lager["stillinger"].values():
            rad["by"] = rad["by"] or by_for_sted(rad.get("sted"))
        rydd(self.lager, self.naa)
        return self.lager

    def lagre(self) -> None:
        if self.lager is not None:
            skriv_lager(self.lager, self.sti)


KJORING = Kjoring()


# ---------------------------------------------------------------- Kildene

class EpostKilde:
    """Én kilde for main.py: stillingene fra én avsender (LinkedIn eller FINN) i én by.

    Oslo-kildene tar også med stillingene som er utenfor begge byene, så de kommer i
    rapporten over fjernede stillinger (med grunnen «Utenfor Oslo og København»).
    """

    def __init__(self, avsender: str, by: str, kjoring: Kjoring | None = None):
        self.avsender = avsender
        self.by = by
        self.KILDE = KILDENAVN[avsender]
        self.navn = f"epostvarsler_{avsender}"         # brukes av HOPP_OVER i main.py
        self._kjoring = kjoring

    @property
    def kjoring(self) -> Kjoring:
        return self._kjoring or KJORING

    @property
    def status(self) -> str:
        return self.kjoring.status

    def hent(self, klient: Klient | None = None, naa: datetime | None = None) -> list[Annonse]:
        from scraper.datoer import naa_oslo
        lager = self.kjoring.start(naa or naa_oslo())
        annonser = []
        for url, rad in lager["stillinger"].items():
            if rad["kilde"] != self.avsender:
                continue
            if rad["by"] == self.by or (rad["by"] is None and self.by == "oslo"):
                annonser.append(til_annonse(url, rad))
        return annonser

    def behandle(self, a: Annonse, regler, klient: Klient, cache, naa: datetime) -> str | None:
        """Alle stegene for én e-poststilling. Returnerer grunnen hvis den fjernes, ellers None."""
        k = self.kjoring
        rad = k.lager["stillinger"][a.url]
        if rad["by"] is None:
            return f"Utenfor Oslo og København: {a.sted or 'sted ikke oppgitt'}"
        if grunn := epost_ut(a, regler):
            return grunn
        # Detaljene: slå opp hvis vi ikke har dem (og det er på tide å prøve igjen).
        if rad["detaljer"] is None:
            finn_detaljer(rad, self.by, k, naa)
        else:
            k.statistikk["fra_for"] += 1
        bruk_detaljer(a, rad)
        if er_utlopt(a.frist, naa):
            return "Utløpt"
        v = vurder_epost(a, regler)
        if not v.med:
            return v.grunn
        anvend(a, v)
        if a.sjekk_frist and rad.get("oppslag") == "ingen_karriereside" and a.selskap:
            k.uten_karriereside.add(a.selskap)
        return None


def lag_kilder(by: str) -> list[EpostKilde]:
    return [EpostKilde(epost.LINKEDIN, by), EpostKilde(epost.FINN, by)]


def til_annonse(url: str, rad: dict) -> Annonse:
    return Annonse(
        tittel=rad["tittel"],
        kilde=KILDENAVN[rad["kilde"]],
        url=url,
        selskap=rad.get("selskap"),
        sted=rad.get("sted"),
        stillingstype=gjett_type(rad["tittel"]),
        publisert=(rad.get("mottatt") or "")[:10] or None,     # dagen varselet kom
    )


def gjett_type(tittel: str) -> str | None:
    """Stillingstypen ut fra tittelen (varslene oppgir den ikke)."""
    t = normaliser(tittel)
    if any(o in t for o in ("sommerjobb", "summer job", "sommerstudent", "sommervikar")):
        return "Sommerjobb"
    if jobindex.gjett_type(tittel) in ("Sommerinternship",) or any(
            o in t for o in ("summer analyst", "summer associate", "sommerinternship", "sommerintern")):
        return "Sommerinternship"
    if typ := jobindex.gjett_type(tittel):
        return typ
    if any(o in t for o in ("vikar", "midlertidig", "engasjement")):
        return "Vikariat"
    if any(o in t for o in ("deltid", "part-time", "part time")):
        return "Deltid"
    if any(o in t for o in ("trainee", "graduate")):
        return "Trainee"
    return None


# ---------------------------------------------------------------- Detaljene

def bruk_detaljer(a: Annonse, rad: dict) -> None:
    """Legger lagrede detaljer inn i annonsen. Uten detaljer: frist «Ikke oppgitt» og «Sjekk frist»."""
    d = rad.get("detaljer")
    if d:
        a.frist, a.lopende_frist = d.get("frist"), bool(d.get("lopende_frist"))
        a.oppstart = d.get("oppstart")
        a.tekst = d.get("tekst") or ""
        a.detaljer_url, a.detaljer_kilde = d.get("url"), d.get("kilde")
        if d.get("kilde") in (DETALJKILDE_NAV, DETALJKILDE_JOBINDEX):
            a.samme_som = d.get("url")
    a.sjekk_frist = a.frist is None and not a.lopende_frist


def finn_detaljer(rad: dict, by: str, k: Kjoring, naa: datetime) -> None:
    """a) NAV (Oslo) / Jobindex fra samme kjøring (København)  b) arbeidsgiverens stillingsliste.
    Første sikre treff brukes. Resultatet lagres i raden (lageret skrives etter kjøringen)."""
    tittel, selskap = rad["tittel"], rad.get("selskap")
    if by == "oslo":
        if d := _fra_nav(tittel, selskap):
            rad["detaljer"], rad["oppslag"] = d, "funnet"
            k.statistikk["nav"] += 1
            return
    elif by == "kobenhavn":
        if d := _fra_jobindex(tittel, selskap):
            rad["detaljer"], rad["oppslag"] = d, "funnet"
            k.statistikk["jobindex"] += 1
            return

    sist = rad.get("sist_sjekket")
    if sist and datetime.fromisoformat(sist) > naa - NYTT_FORSOK:
        k.statistikk["ikke_funnet"] += 1          # prøvd nylig: ikke slå opp igjen ennå
        return
    if k.nye_oppslag >= MAKS_NYE_OPPSLAG:
        k.statistikk["ikke_funnet"] += 1          # nok oppslag i denne kjøringen; neste kjøring tar resten
        return
    k.nye_oppslag += 1
    k.oppslag = k.oppslag or Arbeidsgiveroppslag()
    print(f"  Slår opp hos arbeidsgiveren: {selskap or 'ukjent selskap'}")
    svar = k.oppslag.finn(selskap, tittel, by)
    rad["sist_sjekket"] = naa.isoformat(timespec="seconds")
    if svar.funn:
        f = svar.funn
        rad["detaljer"] = {"frist": f.frist, "lopende_frist": f.lopende, "oppstart": f.oppstart,
                           "tekst": f.tekst, "url": f.url, "kilde": DETALJKILDE_ARBEIDSGIVER}
        rad["oppslag"] = "funnet"
        k.statistikk["arbeidsgiver"] += 1
    else:
        rad["oppslag"] = "ikke_funnet" if svar.liste_url else "ingen_karriereside"
        k.statistikk["ikke_funnet"] += 1


def _fra_nav(tittel: str, selskap: str | None) -> dict | None:
    """Samme stilling i NAVs indeks (aktive annonser i Oslo-området): ett kall for detaljene."""
    indeks = nav.SISTE_INDEKS if nav.SISTE_INDEKS is not None else (nav.les_indeks() or {})
    treff = [u for u, (t, s) in indeks.items() if selskap_likt(s, selskap) and tittel_lik(t, tittel)]
    if len(treff) != 1:          # ingen, eller flere like: ikke sikkert nok
        return None
    url = f"https://arbeidsplassen.nav.no/stillinger/stilling/{treff[0]}"
    try:
        d = nav.hent_detaljer(url, Klient())
    except Exception as feil:
        print(f"  Kunne ikke hente NAV-annonsen: {type(feil).__name__}")
        return None
    if (d.get("status") or "ACTIVE") != "ACTIVE":
        return None
    frist = parse_frist(nav._ren_frist(d.get("frist")))
    tekst = masker_kontakt(d.get("beskrivelse") or "")[:MAKS_TEKST]
    return {"frist": frist.frist, "lopende_frist": frist.lopende,
            "oppstart": nav._ren_oppstart(d.get("oppstart")) or finn_oppstart(tittel, tekst),
            "tekst": tekst, "url": url, "kilde": DETALJKILDE_NAV}


def _fra_jobindex(tittel: str, selskap: str | None) -> dict | None:
    """Samme stilling blant Jobindex-treffene fra denne kjøringen (ingen ekstra kall)."""
    treff = [a for a in jobindex.SISTE_TREFF if samme_stilling(a.tittel, a.selskap, tittel, selskap)
             or (selskap_likt(a.selskap, selskap) and tittel_lik(a.tittel, tittel))]
    if len({a.url for a in treff}) != 1:
        return None
    a = treff[0]
    tekst = masker_kontakt(a.tekst or "")[:MAKS_TEKST]
    return {"frist": a.frist, "lopende_frist": a.lopende_frist, "oppstart": finn_oppstart(tittel, tekst),
            "tekst": tekst, "url": a.url, "kilde": DETALJKILDE_JOBINDEX}


def avslutt() -> None:
    """Skriver lageret og en kort oppsummering (kalles av main.py etter siste by)."""
    k = KJORING
    if k.lager is None:
        return
    k.lagre()
    s = k.statistikk
    print(f"\nE-postvarsler – detaljer: NAV {s['nav']}, Jobindex {s['jobindex']}, "
          f"arbeidsgiverens side {s['arbeidsgiver']}, ikke funnet {s['ikke_funnet']}, "
          f"fra tidligere kjøringer {s['fra_for']}")
    if k.oppslag is not None:
        o = k.oppslag
        print(f"Oppslag hos arbeidsgiverne: {o.klient.antall} vanlige forespørsler, "
              f"{o.js_sider} sider åpnet i nettleser (JavaScript), {o.js_treff} treff via nettleseren")
        o.lukk()
