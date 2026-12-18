"""Tidene i .github/workflows/update.yml: 00:07 og 12:37 i Oslo, både sommer og vinter."""

import re
from pathlib import Path

TEKST = (Path(__file__).parent.parent / ".github" / "workflows" / "update.yml").read_text(encoding="utf-8")


def test_hver_cron_linje_slipper_gjennom_til_riktig_tid():
    cron = re.findall(r'- cron: "(\d+) (\d+) \* \* \*"', TEKST)
    slipper = re.findall(r'"\+0(\d)00 (\d+) (\d+) \* \* \*"', TEKST)
    # Hver cron-linje har nøyaktig én offset i jobben «plan», ellers kjøres den aldri (eller to ganger).
    assert len(cron) == 4 and sorted(cron) == sorted((m, t) for _, m, t in slipper)
    tider = {offset: sorted(f"{(int(t) + int(offset)) % 24:02}:{int(m):02}" for o, m, t in slipper if o == offset)
             for offset in ("1", "2")}
    assert tider == {"1": ["00:07", "12:37"], "2": ["00:07", "12:37"]}
