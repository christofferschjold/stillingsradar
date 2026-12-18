"""Byene Stillingsradar dekker. Hver by har egne kilder, egne stedsregler og egne datafiler.

Slik legges en ny by til (se også SPEC.md, «København»):
1. Lag config/byer/<nøkkel>.yaml med «navn» og «sted» (by/usikker), og ev. regler
   som skal overstyre de felles reglene i config/filters.yaml.
2. Lag kildene i scraper/sources/ (én modul per kilde, samme datamodell).
3. Legg byen til i BYER under, med kildene.
4. Legg byen til i BYER i docs/app.js, så den får en knapp på nettsiden.
"""

from dataclasses import dataclass, field
from pathlib import Path

from scraper.sources import epostvarsler, internshipnorge, jobindex, nav, nhhs, nnucbs, thehub

ROT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class By:
    nokkel: str                          # brukes i filnavn og i adressen (#oslo)
    navn: str                            # vises på nettsiden
    kilder: list = field(default_factory=list)

    @property
    def jobs_sti(self) -> Path:          # leses av nettsiden
        return ROT / "docs" / f"jobs_{self.nokkel}.json"

    @property
    def forst_sett_sti(self) -> Path:
        return ROT / "data" / f"forst_sett_{self.nokkel}.json"

    @property
    def filterlogg_sti(self) -> Path:    # gitignorert
        return ROT / "data" / f"filterlogg_{self.nokkel}.json"

    @property
    def forkastet_sti(self) -> Path:     # gitignorert: rapport over forkastede annonser
        return ROT / "data" / f"forkastet_{self.nokkel}.md"

    @property
    def nye_sti(self) -> Path:           # annonser som er nye i siste kjøring (til varsler)
        return ROT / "docs" / f"nye_{self.nokkel}.json"

    @property
    def nye_24t_sti(self) -> Path:       # annonser sett første gang siste 24 timer, nyeste først
        return ROT / "docs" / f"nye_{self.nokkel}_24t.json"


# E-postvarslene (LinkedIn og FINN) står sist: de slår opp detaljer i NAV- og Jobindex-dataene
# fra samme kjøring, så de kildene må være lest først.
BYER: dict[str, By] = {
    "oslo": By("oslo", "Oslo", [nnucbs, internshipnorge, nhhs, nav, thehub.lag_kilde("oslo"),
                              *epostvarsler.lag_kilder("oslo")]),
    "kobenhavn": By("kobenhavn", "København", [jobindex, thehub.lag_kilde("kobenhavn"),
                                             *epostvarsler.lag_kilder("kobenhavn")]),
}
