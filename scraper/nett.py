"""Felles nettklient: høflig henting av sider og JSON fra kildene."""

import time

import requests
from bs4 import BeautifulSoup

# Tydelig User-Agent, så kildene ser hvem vi er (bare ASCII-tegn er lov i HTTP-hoder).
USER_AGENT = "Stillingsradar/0.1 (personlig, ikke-kommersiell oversikt over stillingsannonser)"


class Klient:
    """Henter fra nettet med pause mellom forespørslene og fast tidsavbrudd."""

    def __init__(self, pause: float = 1.5, timeout: float = 20):
        self.pause = pause
        self.timeout = timeout
        # En Session gjenbruker forbindelsen og sender de samme hodene hver gang.
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "nb-NO,nb;q=0.9,no;q=0.8,da;q=0.7,en;q=0.6",
        })
        self._forrige = 0.0      # tidspunktet for forrige forespørsel
        self.antall = 0          # hvor mange forespørsler vi har gjort (til rapporten)

    def _vent(self) -> None:
        """Sørger for at det går minst `pause` sekunder mellom forespørslene."""
        gatt = time.monotonic() - self._forrige
        if gatt < self.pause:
            time.sleep(self.pause - gatt)

    def hent(self, url: str, params: dict | None = None, headers: dict | None = None) -> requests.Response:
        """GET-forespørsel. Kaster en feil ved 4xx/5xx – ingen nye forsøk i løkke.

        headers: ekstra HTTP-hoder for akkurat denne forespørselen (f.eks. innlogging).
        """
        self._vent()
        try:
            svar = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
        finally:
            self._forrige = time.monotonic()
            self.antall += 1
        svar.raise_for_status()
        # Oppgir ikke serveren tegnsett, gjetter requests ofte feil (æøå blir rot).
        if "charset" not in svar.headers.get("content-type", "").lower():
            svar.encoding = svar.apparent_encoding
        return svar

    def hent_json(self, url: str, params: dict | None = None, headers: dict | None = None):
        return self.hent(url, params, headers).json()

    def post_json(self, url: str, data: dict, headers: dict | None = None):
        """POST med JSON (bare for offentlige søk som krever det, f.eks. Workday-stillingslister)."""
        self._vent()
        try:
            svar = self.session.post(url, json=data, headers=headers, timeout=self.timeout)
        finally:
            self._forrige = time.monotonic()
            self.antall += 1
        svar.raise_for_status()
        return svar.json()

    def hent_html(self, url: str, params: dict | None = None) -> BeautifulSoup:
        return BeautifulSoup(self.hent(url, params).text, "lxml")
