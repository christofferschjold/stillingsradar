"""Behandling av den ferdige lista: sortering (dedup kommer i fase 6)."""

from datetime import datetime, timedelta

from scraper.datoer import frist_tidspunkt, naa_oslo
from scraper.modell import Annonse

# Frister nærmere enn dette havner øverst, før «Søk snarest».
HASTER = timedelta(days=7)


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
