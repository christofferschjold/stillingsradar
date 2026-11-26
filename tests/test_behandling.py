"""Tester for scraper/behandling.py (sortering)."""

from datetime import datetime

from scraper.behandling import sorter
from scraper.datoer import OSLO
from scraper.modell import Annonse

NAA = datetime(2026, 12, 1, 12, 0, tzinfo=OSLO)


def lag(navn, frist=None, lopende=False, relevans=0):
    return Annonse(navn, "Test", f"https://{navn}", frist=frist, lopende_frist=lopende, relevans=relevans)


def test_sortering_etter_spec():
    annonser = [
        lag("ingen_frist", relevans=99),
        lag("des_20_lav", "2026-12-20", relevans=1),
        lag("lopende_lav", lopende=True, relevans=1),
        lag("des_20_hoy", "2026-12-20", relevans=9),
        lag("des_20_kl_12", "2026-12-20T12:00:00+01:00", relevans=0),
        lag("des_15", "2026-12-15"),
        lag("lopende_hoy", lopende=True, relevans=5),
        lag("des_7", "2026-12-07", relevans=0),     # innen 7 dager
        lag("des_3", "2026-12-03", relevans=0),     # innen 7 dager
        lag("des_8_kl_12", "2026-12-08T12:00:00+01:00"),   # akkurat 7 dager: med
        lag("des_8", "2026-12-08"),                 # kl. 23:59 = over 7 dager
    ]
    assert [a.tittel for a in sorter(annonser, NAA)] == [
        "des_3", "des_7", "des_8_kl_12",    # 1. frist innen 7 dager, tidligste først
        "lopende_hoy", "lopende_lav",       # 2. løpende (høyest relevans først)
        "des_8", "des_15",                  # 3. resten med fast frist, tidligste først
        "des_20_kl_12",                     #    kl. 12:00 kommer før «uten klokkeslett» (= 23:59)
        "des_20_hoy", "des_20_lav",         #    lik frist: mest relevant først
        "ingen_frist",                      # 4. ingen frist nederst
    ]
