"""Tester for hele løpet i scraper/main.py, med falske kilder (ingen nettkall)."""

import json
from datetime import datetime
from types import SimpleNamespace

from scraper.datoer import OSLO
from scraper.main import kjor
from scraper.modell import Annonse

NAA = datetime(2026, 11, 27, 13, 0, tzinfo=OSLO)


def lag_liste():
    return [
        Annonse("Summer Internship 2027 i finans", "Falsk", "https://a", sted="Oslo", frist="2026-12-15"),
        Annonse("Sommerjobb i regnskap", "Falsk", "https://b", sted="Oslo", frist="2026-11-01"),
        Annonse("Sommerjobb i regnskap", "Falsk", "https://c", sted="Bergen"),
        Annonse("Senior Analyst", "Falsk", "https://d", sted="Oslo"),
        Annonse("Analytiker", "Falsk", "https://e", sted="Oslo", lopende_frist=True),
    ]


# SimpleNamespace lager et enkelt objekt med attributter – her later det som en kildemodul.
def falsk_kilde(detaljer_feiler=False):
    hentet = []          # husker hvilke annonsesider som ble «hentet»

    def hent_detaljer(url, klient):
        hentet.append(url)
        if detaljer_feiler:
            raise ConnectionError("nede")
        # Annonse e blir et internship først når vi har lest annonsesiden.
        return {"tekst": "Internship i finans." if url == "https://e" else ""}

    def berik(a, d):
        a.tekst = d["tekst"]

    kilde = SimpleNamespace(KILDE="Falsk", hent=lambda k: lag_liste(), DETALJ_VERSJON=1,
                            hent_detaljer=hent_detaljer, berik=berik)
    return kilde, hentet


def kilde_som_feiler():
    def hent(klient):
        raise ConnectionError("nede")
    return SimpleNamespace(KILDE="Nede", hent=hent)


def stier(tmp_path):
    return dict(jobs_sti=tmp_path / "jobs.json", logg_sti=tmp_path / "logg.json",
                cache_sti=tmp_path / "cache.json", forst_sett_sti=tmp_path / "forst_sett.json")


def test_hele_lopet(tmp_path):
    kilde, hentet = falsk_kilde()
    med = kjor([kilde, kilde_som_feiler()], NAA, **stier(tmp_path))

    # Sortert: løpende frist først.
    assert [a.url for a in med] == ["https://e", "https://a"]
    # Annonsesiden hentes bare for annonser som består forfilteret og ikke er utløpt.
    assert hentet == ["https://a", "https://e"]

    data = json.loads((tmp_path / "jobs.json").read_text(encoding="utf-8"))
    assert data["sist_oppdatert"] == "2026-11-27T13:00:00+01:00"
    assert len(data["annonser"]) == 2
    assert "tekst" not in data["annonser"][0]          # internt felt skal ikke ut

    grunner = {r["url"]: r["grunn"] for r in json.loads((tmp_path / "logg.json").read_text(encoding="utf-8"))["annonser"]}
    assert grunner == {
        "https://a": None,
        "https://b": "Utløpt",
        "https://c": "Ikke Oslo: Bergen",
        "https://d": "Tittel: «senior*»",
        "https://e": None,
    }


def test_duplikat_paa_tvers_av_kilder(tmp_path):
    def kilde(navn, url, **felt):
        a = Annonse("Sommerjobb i regnskap", navn, url, selskap="Firma AS", sted="Oslo", **felt)
        return SimpleNamespace(KILDE=navn, hent=lambda k: [a])

    med = kjor([kilde("K1", "https://k1"), kilde("K2", "https://k2", frist="2026-12-20")],
               NAA, **stier(tmp_path))
    assert len(med) == 1
    assert med[0].url == "https://k2"                    # flest utfylte felt (har frist)
    assert len(med[0].id) == 12
    assert med[0].forst_sett == "2026-11-27T13:00:00+01:00"
    logg = json.loads((tmp_path / "logg.json").read_text(encoding="utf-8"))["annonser"]
    assert {r["url"]: r["grunn"] for r in logg}["https://k1"] == "Duplikat av K2: https://k2"


def test_forst_sett_huskes_mellom_kjoringer(tmp_path):
    from datetime import timedelta
    kilde, _ = falsk_kilde()
    forste = {a.url: a.forst_sett for a in kjor([kilde], NAA, **stier(tmp_path))}
    senere = {a.url: a.forst_sett for a in kjor([kilde], NAA + timedelta(hours=12), **stier(tmp_path))}
    assert forste == senere == {"https://a": "2026-11-27T13:00:00+01:00",
                                "https://e": "2026-11-27T13:00:00+01:00"}


def test_kilde_som_feiler_beholder_forrige_annonser(tmp_path):
    from datetime import timedelta

    def kilde(navn, annonser):
        return SimpleNamespace(KILDE=navn, hent=lambda k: annonser)

    def feiler(navn):
        def hent(k):
            raise ConnectionError("nede")
        return SimpleNamespace(KILDE=navn, hent=hent)

    forste = [
        Annonse("Summer Internship i finans", "A", "https://a1", selskap="X", sted="Oslo", frist="2026-12-15"),
        Annonse("Sommerjobb i bank 2027", "A", "https://a2", selskap="Y", sted="Oslo", frist="2026-11-28"),
    ]
    b = [Annonse("Sommerjobb i regnskap", "B", "https://b1", selskap="Z", sted="Oslo", lopende_frist=True)]
    kjor([kilde("A", forste), kilde("B", b)], NAA, **stier(tmp_path))

    # To dager senere er A nede. a2 har utløpt (28. nov), a1 skal beholdes.
    senere = NAA + timedelta(days=2)
    med = kjor([feiler("A"), kilde("B", b)], senere, **stier(tmp_path))
    assert sorted(a.url for a in med) == ["https://a1", "https://b1"]
    a1 = next(a for a in med if a.url == "https://a1")
    assert a1.forst_sett == "2026-11-27T13:00:00+01:00"     # «først sett» er bevart
    logg = json.loads((tmp_path / "logg.json").read_text(encoding="utf-8"))["annonser"]
    assert any(r.get("merknad", "").startswith("Fra forrige kjøring") for r in logg)


def test_cache_brukes_neste_gang(tmp_path):
    kilde, hentet = falsk_kilde()
    kjor([kilde], NAA, **stier(tmp_path))
    kjor([kilde], NAA, **stier(tmp_path))
    assert hentet == ["https://a", "https://e"]         # andre kjøring: alt fra cachen


def test_cachen_lagrer_ikke_kontaktopplysninger(tmp_path):
    kilde, _ = falsk_kilde()
    kilde.hent_detaljer = lambda url, k: {"tekst": "Internship. Kontakt ola@firma.no, tlf. 91 23 45 67."}
    kjor([kilde], NAA, **stier(tmp_path))
    cache = (tmp_path / "cache.json").read_text(encoding="utf-8")
    assert "ola@firma.no" not in cache and "91 23 45 67" not in cache
    assert "[e-post fjernet]" in cache


def test_annonseside_som_feiler_gir_sjekk_krav(tmp_path):
    kilde, _ = falsk_kilde(detaljer_feiler=True)
    med = kjor([kilde], NAA, **stier(tmp_path))
    a = next(a for a in med if a.url == "https://a")
    assert "Annonsesiden kunne ikke leses" in a.sjekk_krav_grunner


def test_meta_nye_og_forkastet_rapport(tmp_path):
    kilde, _ = falsk_kilde()
    kjor([kilde, kilde_som_feiler()], NAA, **stier(tmp_path))

    data = json.loads((tmp_path / "jobs.json").read_text(encoding="utf-8"))
    assert data["meta"] == {"alle_kilder_ok": False, "kilder": {"Falsk": "ok", "Nede": "feil"}}

    nye = json.loads((tmp_path / "nye_oslo.json").read_text(encoding="utf-8"))
    assert nye["generert"] == "2026-11-27T13:00:00+01:00"
    assert sorted(a["url"] for a in nye["annonser"]) == ["https://a", "https://e"]
    assert set(nye["annonser"][0]) == {
        "tittel", "selskap", "stillingstype", "omrade", "sted", "frist", "lopende_frist",
        "url", "forst_sett", "kort_beskrivelse"}
    beskrivelser = {a["url"]: a["kort_beskrivelse"] for a in nye["annonser"]}
    assert beskrivelser == {"https://a": "", "https://e": "Internship i finans."}
    assert all(a["forst_sett"] == "2026-11-27T13:00:00+01:00" for a in nye["annonser"])

    rapport = (tmp_path / "forkastet_oslo.md").read_text(encoding="utf-8")
    nesten = rapport.split("## Nesten kvalifiserte")[1].split("## Bryter flere regler")[0]
    assert "https://c" in nesten                     # bare «Ikke Oslo: Bergen»
    assert "https://b" in rapport.split("## Utløpte")[1]


def test_forkastet_rapport_slaar_sammen_like_annonser(tmp_path):
    def kilde(navn, selskap, tittel, url):
        return SimpleNamespace(KILDE=navn, hent=lambda k: [
            Annonse(tittel, navn, url, selskap=selskap, sted="Oslo",
                    tekst="Internship fra januar til 30. april 2027.")])
    kjor([kilde("Internship Norge", "Livity", "Business Development Intern - Jan-Apr 2027", "https://in"),
          kilde("NAV", "Livity", "Business Development Intern - Jan-Apr 2027", "https://nav"),
          kilde("NHHS", "Livity AS", "Business Development Intern – jan–apr 2027", "https://nhhs")],
         NAA, **stier(tmp_path))
    rapport = (tmp_path / "forkastet_oslo.md").read_text(encoding="utf-8")
    assert rapport.count("Business Development Intern") == 1
    assert "Internship Norge, NAV, NHHS" in rapport


def test_alle_kilder_ok(tmp_path):
    kilde, _ = falsk_kilde()
    kjor([kilde], NAA, **stier(tmp_path))
    data = json.loads((tmp_path / "jobs.json").read_text(encoding="utf-8"))
    assert data["meta"]["alle_kilder_ok"] is True


def test_nye_er_bare_fra_denne_kjoringen(tmp_path):
    from datetime import timedelta

    def nye_etter(kilder, naa):
        kjor(kilder, naa, **stier(tmp_path))
        nye = json.loads((tmp_path / "nye_oslo.json").read_text(encoding="utf-8"))
        assert nye["generert"] == naa.isoformat(timespec="seconds") and "timer" not in nye
        return sorted(a["url"] for a in nye["annonser"])

    kilde, _ = falsk_kilde()
    assert nye_etter([kilde], NAA) == ["https://a", "https://e"]
    # Neste kjøring (11,5 timer senere) har én ny annonse: bare den er med, ikke de fra sist.
    ny = Annonse("Sommerjobb i bank", "Falsk", "https://ny", sted="Oslo", lopende_frist=True)
    kilde.hent = lambda k: lag_liste() + [ny]
    assert nye_etter([kilde], NAA + timedelta(hours=11, minutes=30)) == ["https://ny"]
    # En ekstra kjøring like etter gir ikke samme varsel på nytt.
    assert nye_etter([kilde], NAA + timedelta(hours=11, minutes=35)) == []


def test_nye_24t_har_begge_kjoringene_nyeste_forst(tmp_path):
    from datetime import timedelta

    def nye_24t():
        return json.loads((tmp_path / "nye_oslo_24t.json").read_text(encoding="utf-8"))

    kilde, _ = falsk_kilde()
    kjor([kilde], NAA, **stier(tmp_path))
    ny = Annonse("Sommerjobb i bank", "Falsk", "https://ny", sted="Oslo", lopende_frist=True)
    kilde.hent = lambda k: lag_liste() + [ny]
    neste = NAA + timedelta(hours=11, minutes=30)
    kjor([kilde], neste, **stier(tmp_path))

    data = nye_24t()
    assert data["generert"] == neste.isoformat(timespec="seconds")
    assert [a["url"] for a in data["annonser"]] == ["https://ny", "https://e", "https://a"]
    assert [a["forst_sett"] for a in data["annonser"]] == [
        "2026-11-28T00:30:00+01:00", "2026-11-27T13:00:00+01:00", "2026-11-27T13:00:00+01:00"]
    # Samme felt som nye_oslo.json, og den fila har fortsatt bare annonsene fra siste kjøring.
    nye = json.loads((tmp_path / "nye_oslo.json").read_text(encoding="utf-8"))
    assert set(data["annonser"][0]) == set(nye["annonser"][0]) and set(data) == set(nye)
    assert [a["url"] for a in nye["annonser"]] == ["https://ny"]

    # Mer enn 24 timer etter første kjøring er bare den nye annonsen igjen.
    kjor([kilde], NAA + timedelta(hours=24, minutes=5), **stier(tmp_path))
    assert [a["url"] for a in nye_24t()["annonser"]] == ["https://ny"]


def test_nye_tommes_naar_alle_kildene_feiler(tmp_path):
    from datetime import timedelta
    kilde, _ = falsk_kilde()
    kjor([kilde], NAA, **stier(tmp_path))
    kjor([kilde_som_feiler()], NAA + timedelta(hours=12), **stier(tmp_path))
    assert json.loads((tmp_path / "nye_oslo.json").read_text(encoding="utf-8"))["annonser"] == []
    assert len(json.loads((tmp_path / "jobs.json").read_text(encoding="utf-8"))["annonser"]) == 2


def test_by_uten_kilder_skriver_tom_datafil(tmp_path):
    jobs = tmp_path / "jobs_kobenhavn.json"
    assert kjor([], naa=NAA, jobs_sti=jobs, by="kobenhavn") == []
    data = json.loads(jobs.read_text(encoding="utf-8"))
    assert data == {"sist_oppdatert": "2026-11-27T13:00:00+01:00",
                    "meta": {"alle_kilder_ok": False, "kilder": {}}, "annonser": []}


def test_byene_har_egne_datafiler():
    from scraper.byer import BYER
    assert BYER["oslo"].jobs_sti.name == "jobs_oslo.json"
    assert BYER["kobenhavn"].jobs_sti.name == "jobs_kobenhavn.json"
    assert BYER["oslo"].forst_sett_sti.name == "forst_sett_oslo.json"
    assert [k.KILDE for k in BYER["kobenhavn"].kilder] == [
        "Jobindex", "The Hub", "LinkedIn (e-postvarsel)", "FINN (e-postvarsel)"]
    # E-postvarslene står sist, etter kildene de slår opp detaljer i (NAV og Jobindex).
    assert [k.KILDE for k in BYER["oslo"].kilder][-4:] == [
        "NAV / arbeidsplassen.no", "The Hub", "LinkedIn (e-postvarsel)", "FINN (e-postvarsel)"]


def test_ingen_annonser_endrer_ikke_jobs_json(tmp_path):
    kjor([kilde_som_feiler()], NAA, **stier(tmp_path))
    assert not (tmp_path / "jobs.json").exists()


def test_forrige_annonser_faar_ny_kategori(tmp_path):
    """Kilden svarte ikke: annonsene beholdes, men kategorien regnes ut med dagens regler."""
    s = stier(tmp_path)
    gammel = Annonse("Studentermedhjælper i Finance - AI i praksis", "Nede", "https://x", stillingstype="Studiejobb",
                     kategori="internship", sted="Oslo", id="1").til_dict()
    s["jobs_sti"].write_text(json.dumps({"annonser": [gammel]}), encoding="utf-8")
    med = kjor([falsk_kilde()[0], kilde_som_feiler()], NAA, **s)
    assert next(a for a in med if a.url == "https://x").kategori == "deltid"


def test_jobbfilene_har_gyldig_kategori():
    """Hver annonse på siden har nøyaktig én kategori, så «Alle» = «Deltidsstillinger» + «Internships»."""
    from scraper.byer import BYER
    for by in BYER.values():
        annonser = json.loads(by.jobs_sti.read_text(encoding="utf-8"))["annonser"]
        assert [a["tittel"] for a in annonser if a["kategori"] not in ("internship", "deltid")] == [], by.navn
        antall = [sum(a["kategori"] == k for a in annonser) for k in ("internship", "deltid")]
        assert sum(antall) == len(annonser) == len({a["id"] for a in annonser})
