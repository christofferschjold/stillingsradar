"""Tester for scraper/behandling.py (sortering)."""

from scraper.behandling import sorter
from scraper.modell import Annonse


def lag(navn, frist=None, lopende=False, relevans=0):
    return Annonse(navn, "Test", f"https://{navn}", frist=frist, lopende_frist=lopende, relevans=relevans)


def test_sortering_etter_spec():
    annonser = [
        lag("ingen_frist", relevans=99),
        lag("des_10_lav", "2026-12-10", relevans=1),
        lag("lopende_lav", lopende=True, relevans=1),
        lag("des_10_hoy", "2026-12-10", relevans=9),
        lag("des_10_kl_12", "2026-12-10T12:00:00+01:00", relevans=0),
        lag("des_5", "2026-12-05"),
        lag("lopende_hoy", lopende=True, relevans=5),
    ]
    assert [a.tittel for a in sorter(annonser)] == [
        "lopende_hoy", "lopende_lav",       # 1. løpende øverst (høyest relevans først)
        "des_5",                            # 2. tidligste frist først
        "des_10_kl_12",                     #    kl. 12:00 kommer før «uten klokkeslett» (= 23:59)
        "des_10_hoy", "des_10_lav",         # 3. lik frist: mest relevant først
        "ingen_frist",                      # 4. ingen frist nederst
    ]
