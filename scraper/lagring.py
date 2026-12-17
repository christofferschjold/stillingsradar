"""Lagring: skriver docs/jobs.json (til nettsiden) og data/filterlogg.json (til meg)."""

import json
from datetime import datetime, timedelta
from pathlib import Path

from scraper.beskrivelse import kort_beskrivelse
from scraper.modell import Annonse
from scraper.tekst import masker_kontakt

ROT = Path(__file__).resolve().parent.parent
# Cachen deles av alle byene (nøkkelen er annonsens URL).
# Datafilene per by (jobs, forst_sett, filterlogg) står i scraper/byer.py.
CACHE_STI = ROT / "data" / "detaljcache.json"

# Oppføringer i cachen som ikke er brukt på så lenge, slettes.
CACHE_LEVETID = timedelta(days=14)
# Feltene fra annonsen som tas med i nye_<by>.json (i tillegg til kort_beskrivelse).
# nye_<by>_24t.json: annonser sett første gang så mange timer tilbake (begge kjøringene i døgnet).
NYE_24T_TIMER = 24
NYE_FELT = ("tittel", "selskap", "stillingstype", "omrade", "sted", "frist", "lopende_frist", "url", "forst_sett")


class Detaljcache:
    """Husker det vi har lest fra annonsesider, så hver side bare hentes én gang.

    Fila ser slik ut:
    { "<url>": {"versjon": 1, "hentet": "...", "sist_brukt": "...", "detaljer": {...}} }
    «versjon» er kildens DETALJ_VERSJON: endres tolkingen, øker vi tallet,
    og gamle oppføringer hentes på nytt.
    """

    def __init__(self, naa: datetime, sti: Path = CACHE_STI):
        self.sti = sti
        self.naa = naa
        self.data: dict = json.loads(sti.read_text(encoding="utf-8")) if sti.exists() else {}
        self.treff = 0     # antall hentet fra cachen i denne kjøringen
        self.nye = 0       # antall hentet fra nettet i denne kjøringen

    def hent(self, url: str, versjon: int) -> dict | None:
        """Detaljene for url, eller None hvis de mangler eller er fra en eldre versjon."""
        rad = self.data.get(url)
        if rad is None or rad.get("versjon") != versjon:
            return None
        rad["sist_brukt"] = self.naa.isoformat(timespec="seconds")
        self.treff += 1
        return rad["detaljer"]

    def lagre(self, url: str, versjon: int, detaljer: dict) -> dict:
        """Lagrer detaljene uten e-poster og telefonnumre, og returnerer det som ble lagret."""
        detaljer = masker_kontakt(detaljer)
        tid = self.naa.isoformat(timespec="seconds")
        self.data[url] = {"versjon": versjon, "hentet": tid, "sist_brukt": tid, "detaljer": detaljer}
        self.nye += 1
        return detaljer

    def skriv(self) -> None:
        """Lagrer cachen og sletter oppføringer som ikke er brukt på CACHE_LEVETID."""
        grense = self.naa - CACHE_LEVETID
        self.data = {url: rad for url, rad in self.data.items()
                     if datetime.fromisoformat(rad["sist_brukt"]) >= grense}
        _skriv_json(self.sti, self.data)


def _skriv_json(sti: Path, data) -> None:
    sti.parent.mkdir(parents=True, exist_ok=True)
    # ensure_ascii=False: æøå skrives som vanlige tegn, ikke som escape-koder.
    tekst = json.dumps(data, ensure_ascii=False, indent=2)
    sti.write_text(tekst + "\n", encoding="utf-8", newline="\n")


def skriv_jobs(annonser: list[Annonse], tidspunkt: datetime, sti: Path,
               kildestatus: dict[str, str] | None = None) -> None:
    """Skriver annonsene (bare de offentlige feltene), tidspunktet og status for kildene.

    meta.alle_kilder_ok er True bare når ingen kilder feilet. Nettsiden sletter
    gamle «krysset ut»-rader for annonser som er borte, bare når den er True –
    så en kilde som feiler én natt, ikke sletter kryssene.
    «hoppet over» (manuell kjøring uten kilden, eller e-postvarsler uten innlogging) regnes
    ikke som feil: annonsene derfra er beholdt, så ingenting forsvinner.
    """
    kildestatus = kildestatus or {}
    _skriv_json(sti, {
        "sist_oppdatert": tidspunkt.isoformat(timespec="seconds"),
        "meta": {
            "alle_kilder_ok": bool(kildestatus) and all(s in ("ok", "hoppet over") for s in kildestatus.values()),
            "kilder": kildestatus,
        },
        "annonser": [a.til_dict() for a in annonser],
    })


def skriv_nye(annonser: list[Annonse], tidspunkt: datetime, sti: Path) -> list[Annonse]:
    """Annonser som er nye i denne kjøringen (grunnlag for varselet etter hver oppdatering).

    sett_forst_sett() gir nye annonser kjøringens tidspunkt. Derfor er forst_sett lik
    «generert» bare for dem, og hver annonse kommer med i nøyaktig én kjøring.
    """
    generert = tidspunkt.isoformat(timespec="seconds")
    nye = [a for a in annonser if a.forst_sett == generert]
    _skriv_json(sti, {
        "generert": generert,
        "annonser": [_nye_rad(a) for a in nye],
    })
    return nye


def skriv_nye_24t(annonser: list[Annonse], tidspunkt: datetime, sti: Path,
                  timer: int = NYE_24T_TIMER) -> list[Annonse]:
    """Annonser sett første gang de siste `timer` timene, nyeste først. Samme format som nye_<by>.json."""
    grense = tidspunkt - timedelta(hours=timer)
    nye = [a for a in annonser if a.forst_sett and datetime.fromisoformat(a.forst_sett) >= grense]
    # sorted er stabil: annonser fra samme kjøring beholder rekkefølgen fra jobs-fila (frist).
    nye = sorted(nye, key=lambda a: datetime.fromisoformat(a.forst_sett), reverse=True)
    _skriv_json(sti, {
        "generert": tidspunkt.isoformat(timespec="seconds"),
        "annonser": [_nye_rad(a) for a in nye],
    })
    return nye


def _nye_rad(a: Annonse) -> dict:
    # ** pakker ut ordboka med feltene, så kort_beskrivelse kommer til slutt i samme ordbok.
    return {**{felt: getattr(a, felt) for felt in NYE_FELT}, "kort_beskrivelse": kort_beskrivelse(a)}


def skriv_forkastet(rader: list[dict], tidspunkt: datetime, bynavn: str, sti: Path,
                    epost_rader: list[dict] | None = None,
                    uten_karriereside: list[str] | None = None) -> None:
    """Markdown-rapport over forkastede annonser. «Nesten kvalifiserte» (bare én regel) øverst.

    rader: [{"tittel", "selskap", "kilde", "url", "brudd": [regel, ...]}]
    epost_rader: fjernede stillinger fra e-postvarslene (egen del, med grunnen).
    uten_karriereside: selskaper der vi ikke fant noen stillingsliste (None = ingen e-postkilder).
    """
    def celle(tekst) -> str:
        return str(tekst or "Ikke oppgitt").replace("|", "\\|").replace("\n", " ")

    def tabell(liste: list[dict], vis_alle_brudd: bool) -> list[str]:
        linjer = ["| Tittel | Selskap | Kilde | Regel | Lenke |", "|---|---|---|---|---|"]
        for r in liste:
            regel = "; ".join(r["brudd"]) if vis_alle_brudd else r["brudd"][0]
            linjer.append(f"| {celle(r['tittel'])} | {celle(r['selskap'])} | {celle(r['kilde'])} "
                          f"| {celle(regel)} | [Se annonse]({r['url']}) |")
        return linjer

    utlopt = [r for r in rader if "Utløpt" in r["brudd"]]
    resten = [r for r in rader if "Utløpt" not in r["brudd"]]
    nesten = sorted([r for r in resten if len(r["brudd"]) == 1], key=lambda r: (r["brudd"][0], r["tittel"]))
    flere = sorted([r for r in resten if len(r["brudd"]) > 1], key=lambda r: (len(r["brudd"]), r["tittel"]))

    linjer = [
        f"# Forkastede annonser – {bynavn}",
        "",
        f"Generert {tidspunkt.strftime('%d.%m.%Y kl. %H:%M')}. {len(rader)} forkastet:",
        f"{len(nesten)} nesten kvalifiserte, {len(flere)} som bryter flere regler, {len(utlopt)} utløpte.",
        "",
        "Annonser som ble forkastet før annonsesiden ble hentet, er bare vurdert på tittel og sted,",
        "så tekstregler kan ha slått til i tillegg. Duplikater står ikke her.",
        "",
        f"## Nesten kvalifiserte – stoppet av bare én regel ({len(nesten)})",
        "",
        *tabell(nesten, vis_alle_brudd=False),
        "",
        f"## Bryter flere regler ({len(flere)})",
        "",
        *tabell(flere, vis_alle_brudd=True),
        "",
        f"## Utløpte ({len(utlopt)})",
        "",
        *tabell(utlopt, vis_alle_brudd=True),
        "",
    ]
    if epost_rader is not None or uten_karriereside is not None:
        epost_rader = sorted(epost_rader or [], key=lambda r: (r["brudd"][0], r["tittel"]))
        linjer += [
            f"## Fra e-postvarslene – fjernet ({len(epost_rader)})",
            "",
            "Stillinger fra LinkedIn- og FINN-varslene som ble fjernet, med grunnen. Bare «alltid ut»-reglene,",
            "steder utenfor Oslo og København, utløpte og duplikater fjerner en e-poststilling.",
            "",
            *tabell(epost_rader, vis_alle_brudd=True),
            "",
            f"## Fant ikke karriereside ({len(uten_karriereside or [])})",
            "",
            "Selskaper med e-poststillinger på siden der vi ikke fant noen stillingsliste. Legg til",
            "adressen til stillingslista i config/karrieresider.yaml («Selskap: https://…»).",
            "",
            *[f"- {celle(s)}" for s in uten_karriereside or []],
            "",
        ]
    sti.parent.mkdir(parents=True, exist_ok=True)
    sti.write_text("\n".join(linjer), encoding="utf-8", newline="\n")


def les_forst_sett(sti: Path) -> dict:
    """{id: {"forst_sett": ISO, "sist_sett": ISO}} – tom hvis fila ikke finnes ennå."""
    return json.loads(sti.read_text(encoding="utf-8")) if sti.exists() else {}


def skriv_forst_sett(historikk: dict, sti: Path) -> None:
    _skriv_json(sti, historikk)


def skriv_filterlogg(logg: list[dict], tidspunkt: datetime, sti: Path) -> None:
    """Hva som ble tatt ut eller fikk «Sjekk krav», og hvorfor."""
    _skriv_json(sti, {"tidspunkt": tidspunkt.isoformat(timespec="seconds"), "annonser": logg})
