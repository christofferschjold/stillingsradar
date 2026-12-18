"""Headless Chromium (Playwright) for stillingslister som bare vises med JavaScript.

Brukes BARE av oppslaget hos arbeidsgiverne (scraper/arbeidsgiver.py), og bare når vanlig
henting av siden ikke ga stillingen. Samme høflighet som ellers:
- samme User-Agent og samme pause mellom sidene som Klient (nett.py),
- robots.txt sjekkes av den som kaller (Arbeidsgiveroppslag._kan_hente),
- forespørsler til LinkedIn, FINN og søkemotorer blokkeres, også når en side prøver å laste dem,
- bilder, skrifter og video lastes ikke (raskere og mindre belastning).

Mangler Playwright eller Chromium, slås nettleseren bare av (med én beskjed i loggen).
"""

import time
from urllib.parse import urlparse

from scraper.nett import USER_AGENT, Klient

SIDE_TIDSAVBRUDD_MS = 20_000
VENT_PAA_NETT_MS = 6_000          # så lenge vi venter på at JavaScript har hentet lista
UNNGAA_TYPER = {"image", "font", "media"}


class Nettleser:
    """Starter Chromium først når den trengs, og gjenbruker den resten av kjøringen."""

    def __init__(self, klient: Klient, forbudt):
        self.klient = klient            # brukes til pausen mellom forespørslene
        self.forbudt = forbudt          # regex for verter som aldri skal kontaktes
        self._pw = self._nettleser = self._kontekst = None
        self.av = False                 # True hvis Playwright ikke kan startes
        self.antall = 0

    @classmethod
    def hvis_tilgjengelig(cls, klient: Klient, forbudt) -> "Nettleser | None":
        try:
            import playwright.sync_api  # noqa: F401  (bare for å se om pakken finnes)
        except ImportError:
            print("  Playwright er ikke installert: JavaScript-sider hos arbeidsgiverne hoppes over.")
            return None
        return cls(klient, forbudt)

    def _start(self) -> bool:
        if self.av:
            return False
        if self._kontekst is not None:
            return True
        try:
            from playwright.sync_api import sync_playwright
            self._pw = sync_playwright().start()
            self._nettleser = self._pw.chromium.launch(headless=True)
            self._kontekst = self._nettleser.new_context(user_agent=USER_AGENT, locale="nb-NO",
                                                         java_script_enabled=True)
            self._kontekst.route("**/*", self._filtrer)
        except Exception as feil:
            print(f"  Kunne ikke starte Chromium ({type(feil).__name__}): JavaScript-sider hoppes over.")
            self.av = True
            self.lukk()
            return False
        return True

    def _filtrer(self, route) -> None:
        """Stopper forespørsler til forbudte nettsteder og tunge filer (bilder, skrifter, video)."""
        req = route.request
        vert = (urlparse(req.url).hostname or "").lower()
        if self.forbudt.search(vert) or req.resource_type in UNNGAA_TYPER:
            route.abort()
        else:
            route.continue_()

    def hent_html(self, url: str) -> tuple[str, str] | None:
        """(endelig adresse, HTML etter at JavaScript har kjørt), eller None."""
        if not self._start():
            return None
        self.klient._vent()                       # samme pause som vanlige forespørsler
        side = self._kontekst.new_page()
        try:
            svar = side.goto(url, wait_until="domcontentloaded", timeout=SIDE_TIDSAVBRUDD_MS)
            if svar is None or svar.status >= 400:
                return None
            try:
                side.wait_for_load_state("networkidle", timeout=VENT_PAA_NETT_MS)
            except Exception:
                pass                              # noen sider blir aldri helt stille; bruk det vi har
            endelig = side.url
            if self.forbudt.search((urlparse(endelig).hostname or "").lower()):
                return None
            return endelig, side.content()
        except Exception:
            return None
        finally:
            side.close()
            self.klient._forrige = time.monotonic()
            self.klient.antall += 1
            self.antall += 1

    def lukk(self) -> None:
        for ting, metode in ((self._kontekst, "close"), (self._nettleser, "close"), (self._pw, "stop")):
            try:
                if ting is not None:
                    getattr(ting, metode)()
            except Exception:
                pass
        self._pw = self._nettleser = self._kontekst = None
