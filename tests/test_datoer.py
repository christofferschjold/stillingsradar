"""Tester for scraper/datoer.py."""

from datetime import date, datetime

from scraper.datoer import (OSLO, Frist, er_utlopt, finn_datoer, finn_frist_i_tekst,
                            frist_tidspunkt, norsk_dato, parse_frist, vis_frist)


# --- parse_frist: fristfelt slik kildene skriver dem ---

def test_tall_med_kort_aarstall():          # Internship Norge
    assert parse_frist("26.11.26") == Frist("2026-11-26")


def test_tall_med_langt_aarstall():         # NHHS
    assert parse_frist("13.12.2026") == Frist("2026-12-13")


def test_lopende():
    assert parse_frist("Løpende") == Frist(None, lopende=True)
    assert parse_frist("Fortløbende") == Frist(None, lopende=True)


def test_ord_med_klokkeslett_vintertid():
    assert parse_frist("21. desember 2026, kl. 12:00") == Frist("2026-12-21T12:00:00+01:00")


def test_ord_med_klokkeslett_sommertid():
    assert parse_frist("15. juni 2027 kl. 12.00") == Frist("2027-06-15T12:00:00+02:00")


def test_dansk_og_forkortet_maaned():
    assert parse_frist("15. marts 2027") == Frist("2027-03-15")
    assert parse_frist("Søknadsfrist: 3. jan. 2027") == Frist("2027-01-03")


def test_iso_fra_api():                     # NAV
    assert parse_frist("2026-12-21") == Frist("2026-12-21")
    assert parse_frist("2026-12-21T12:00:00") == Frist("2026-12-21T12:00:00+01:00")
    assert parse_frist("2026-12-21T11:00:00Z") == Frist("2026-12-21T12:00:00+01:00")


def test_neste_dato_er_ikke_klokkeslett():
    assert parse_frist("13.12.2026 14.12.2026") == Frist("2026-12-13")


def test_ugyldig_eller_tom():
    assert parse_frist(None) == Frist(None)
    assert parse_frist("") == Frist(None)
    assert parse_frist("Ikke oppgitt") == Frist(None)
    assert parse_frist("31.02.2027") == Frist(None)


# --- finn_frist_i_tekst: frist inne i en annonsetekst ---

def test_frist_i_tekst_hopper_over_andre_datoer():
    tekst = "Stillingen starter 1.3.2027. Søknadsfrist: 10. desember 2026 kl. 12:00."
    assert finn_frist_i_tekst(tekst) == Frist("2026-12-10T12:00:00+01:00")


def test_frist_i_tekst_lopende():
    assert finn_frist_i_tekst("Ansøgningsfrist: løbende") == Frist(None, lopende=True)


def test_frist_i_tekst_uten_aarstall():
    tekst = "Søk så snart som mulig og senest innen torsdag 29. oktober kl. 12.00."
    assert finn_frist_i_tekst(tekst, referanse=date(2026, 10, 13)) == Frist("2026-10-29T12:00:00+01:00")


def test_frist_i_tekst_uten_aarstall_neste_aar():
    # Publisert i desember, frist i januar -> året etter.
    assert finn_frist_i_tekst("Søknadsfrist: 5. januar", referanse=date(2026, 12, 1)) == Frist("2027-01-05")


def test_frist_uten_aarstall_krever_referanse():
    assert finn_frist_i_tekst("Søknadsfrist: 5. januar") == Frist(None)


def test_frist_i_tekst_mangler():
    assert finn_frist_i_tekst("Ingen datoer her") == Frist(None)


# --- finn_datoer: brukes til arbeidsperiode ---

def test_finn_datoer_periode():
    assert finn_datoer("fra 2. januar til 30. juni 2027") == [date(2027, 6, 30)]


def test_finn_datoer_maaned_og_aar():
    assert finn_datoer("oppstart august 2027") == [date(2027, 8, 31)]


def test_finn_datoer_teller_ikke_dobbelt():
    assert finn_datoer("26. februar 2027") == [date(2027, 2, 26)]


# --- frist_tidspunkt og er_utlopt ---

def test_uten_klokkeslett_er_2359():
    assert frist_tidspunkt("2026-12-21") == datetime(2026, 12, 21, 23, 59, tzinfo=OSLO)


def test_er_utlopt():
    kveld = datetime(2026, 12, 21, 23, 0, tzinfo=OSLO)
    natt = datetime(2026, 12, 22, 0, 1, tzinfo=OSLO)
    assert not er_utlopt("2026-12-21", naa=kveld)
    assert er_utlopt("2026-12-21", naa=natt)
    assert er_utlopt("2026-12-21T12:00:00+01:00", naa=kveld)
    assert not er_utlopt(None, naa=natt)


def test_norsk_dato():
    assert norsk_dato(date(2027, 6, 30)) == "30. juni 2027"


def test_vis_frist():
    assert vis_frist("2026-12-21T12:00:00+01:00") == "21. desember 2026, kl. 12:00"
    assert vis_frist("2026-12-21") == "21. desember 2026"
    assert vis_frist(None) == "Ikke oppgitt"
