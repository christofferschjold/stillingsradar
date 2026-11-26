"""Behandling av den ferdige lista: sortering (dedup kommer i fase 6)."""

from scraper.datoer import frist_tidspunkt
from scraper.modell import Annonse


def sorteringsnokkel(a: Annonse) -> tuple:
    """Python sorterer tupler felt for felt: først gruppe, så tidspunkt, så relevans.

    Gruppe 0: løpende frist («Søk snarest»)
    Gruppe 1: fast frist, tidligste først (uten klokkeslett = kl. 23:59)
    Gruppe 2: ingen frist oppgitt
    -a.relevans gjør at høyest relevans kommer først ved lik frist.
    """
    if a.lopende_frist:
        return (0, 0.0, -a.relevans)
    tidspunkt = frist_tidspunkt(a.frist)
    if tidspunkt is None:
        return (2, 0.0, -a.relevans)
    return (1, tidspunkt.timestamp(), -a.relevans)


def sorter(annonser: list[Annonse]) -> list[Annonse]:
    return sorted(annonser, key=sorteringsnokkel)
