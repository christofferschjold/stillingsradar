"""Tester lesingen av annonser i Edge Function-en (supabase/functions/hent-annonse/tolk.js).

Koden er JavaScript, så den kjøres i Chrome. Ingen nettkall: sidene under er oppdiktet.
"""

import json
import queue
import shutil
import subprocess
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from scraper import lag_regler_js
from scraper.beskrivelse import KUTTET_LENGDE, kort_beskrivelse
from scraper.kategori import finn_kategori
from tests.test_filtrering import KATEGORITILFELLER
from scraper.modell import Annonse
from tests.test_innlogging import CHROME

MAPPE = lag_regler_js.UT.parent


@pytest.fixture
def js(tmp_path):
    """js(uttrykk, data) regner ut et JavaScript-uttrykk der T = tolk.js og d = data."""
    if CHROME is None:
        pytest.skip("Chrome er ikke installert")
    side, svar = {}, queue.Queue()

    class Server(SimpleHTTPRequestHandler):
        def do_GET(self):
            navn = self.path.lstrip("/")
            data = side["html"].encode() if not navn else (MAPPE / navn).read_bytes() if navn in ("tolk.js", "regler.js") else None
            if data is None:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript" if navn else "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            svar.put(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def kjor(uttrykk, data=None):
        d = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")       # </script> i data skal ikke avslutte skriptet
        side["html"] = f"""<meta charset="utf-8"><script type="module">
            let ut;
            try {{ const T = await import("/tolk.js"); const d = {d}; ut = {{ ok: {uttrykk} }}; }}
            catch (f) {{ ut = {{ feil: String(f) }}; }}
            await fetch("/svar", {{ method: "POST", body: JSON.stringify(ut) }});
        </script>"""
        p = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={tmp_path}",
                              f"http://127.0.0.1:{server.server_port}/"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            r = svar.get(timeout=30)
        finally:
            p.kill()
            p.wait()
        assert "feil" not in r, r
        return r["ok"]

    yield kjor
    server.shutdown()
    server.server_close()


def test_regler_js_er_oppdatert():
    """Er filters.yaml endret, må regler.js lages på nytt (og funksjonen legges ut på nytt)."""
    assert lag_regler_js.UT.read_text(encoding="utf-8") == lag_regler_js.lag(), "Kjør: python -m scraper.lag_regler_js"


def test_lenker_som_ikke_skal_hentes(js):
    nei = ["https://www.linkedin.com/jobs/view/1", "https://no.linkedin.com/jobs/view/1", "https://lnkd.in/x",
           "https://www.finn.no/job/ad/1", "http://localhost/x", "http://127.0.0.1/", "http://2130706433/", "http://0x7f.1/",
           "http://[::1]/", "https://a.internal/", "https://example.com:8080/", "https://a:b@example.com/", "file:///etc/passwd",
           "javascript:alert(1)", "tull", ""]
    ja = ["https://arbeidsplassen.nav.no/stillinger/stilling/abc", "https://finnejobb.no/1", "https://notlinkedin.com/1"]
    svar = js("d.map((l) => T.sjekkLenke(l).url?.href ?? null)", nei + ja + ["https://www.jobindex.dk/c?t=h1726253&ctx=w"])
    assert svar == [None] * len(nei) + ja + ["https://www.jobindex.dk/vis-job/h1726253"]


def test_json_ld_leses_forst(js):
    jobb = {"@context": "https://schema.org", "@graph": [{"@type": "WebSite", "name": "X"}, {
        "@type": "JobPosting", "title": "Internship &amp; analyse", "hiringOrganization": {"name": "Testfirma AS"},
        "jobLocation": [{"address": {"addressLocality": "OSLO"}}], "validThrough": "2027-01-10T22:59:59Z",
        "employmentType": ["INTERN"], "description": "<h3>Arbeidsoppgaver</h3><ul><li>Følge opp budsjett og prognoser for ledelsen</li>"
        "<li>Ta kontakt med Kari Nordmann på 912 34 567</li></ul><h3>Kvalifikasjoner</h3><p>Student. " + "Fyll. " * 40 + "</p>"}]}
    html = ('<title>Feil tittel</title><meta property="og:title" content="Feil">'
            f'<script type="application/ld+json">{json.dumps(jobb)}</script><main><p>Oppstart: juni 2027</p></main>')
    f = js("T.tolkSide(d, 'https://example.com/1', '2026-12-17')", html)
    assert f == {"tittel": "Internship & analyse", "selskap": "Testfirma AS", "sted": "Oslo", "frist": "2027-01-10",
                 "lopende_frist": False, "oppstart": "juni 2027", "stillingstype": "Internship", "omrade": "Analyse",
                 "kategori": "internship", "kort_beskrivelse": "Følge opp budsjett og prognoser for ledelsen"}


def test_uten_json_ld_brukes_tittel_og_faste_felt(js):
    """Samme oppbygning som arbeidsplassen.no: ikonnavn og dt/dd som ledetekster."""
    html = """<title>x</title><meta property="og:title" content="Controller (vikariat) - arbeidsplassen.no">
      <nav>Sted Feil</nav><main><h1>Controller (vikariat)</h1><svg><title>Arbeidsgiver</title><path/></svg><p>Testfirma AS</p>
      <svg><title>Sted</title></svg><p>Testveien 1 A, 0754 Oslo</p><dl><dt>Type ansettelse</dt><dd>Vikariat, heltid 100%</dd></dl>
      <p>Søk senest mandag 21. desember</p><div class="arb-rich-text job-posting-text"><p>Du får ansvar for budsjett og rapportering i avdelingen.</p></div>
      <h2>Kontaktperson for stillingen</h2><p>Kari Nordmann</p><h2>Lignende annonser</h2><p>Oppstart: feil</p></main>"""
    f = js("T.tolkSide(d, 'https://arbeidsplassen.nav.no/1', '2026-12-17')", html)
    assert f == {"tittel": "Controller (vikariat)", "selskap": "Testfirma AS", "sted": "Oslo", "frist": "2026-12-21",
                 "lopende_frist": False, "oppstart": None, "stillingstype": "Vikariat", "omrade": "Økonomi og regnskap",
                 "kategori": "deltid", "kort_beskrivelse": "Du får ansvar for budsjett og rapportering i avdelingen."}


def test_jobindex_leser_bare_selve_annonsen(js):
    html = """<title>Studentermedhjælper til Regnskab - 1234567 | Jobindex</title><meta property="og:site_name" content="Jobindex">
      <p>Ansøgningsfrist: 1. januar 2027 (en annen annonse)</p>
      <div class="jix-toolbar-top__company"><a href="#">Testfirma A/S</a></div>
      <div class="jobad-element-area"><span class="jix_robotjob--area">2620 Albertslund</span></div>
      <p>Du får ansvar for bogføring og afstemning i et lille team.</p><p>Ansøgningsfrist: løbende</p>
      <div class="jix-toolbar__companyprofile"><p>Se 12 andre job</p></div>"""
    f = js("T.tolkSide(d, 'https://www.jobindex.dk/vis-job/h1234567', '2026-12-17')", html)
    assert (f["tittel"], f["selskap"], f["sted"]) == ("Studentermedhjælper til Regnskab", "Testfirma A/S", "Albertslund")
    assert f["lopende_frist"] and f["frist"] is None
    assert (f["stillingstype"], f["kategori"], f["omrade"]) == ("Studiejobb", "deltid", "Økonomi og regnskap")
    assert f["kort_beskrivelse"].startswith("Du får ansvar for bogføring og afstemning i et lille team.")
    assert "Se 12 andre job" not in f["kort_beskrivelse"]


def test_frister(js):
    tekster = ["Søknadsfrist: 11. januar 2027", "Deadline 3.2.2027", "Søknadsfrist: Løpende", "Søk senest 5. januar",
               "Søk senest mandag 14. desember", "Ingen dato her", "Søknadsfrist: 31. februar 2027"]
    assert js("d.map((t) => { const f = T.finnFrist(t, '2026-12-17'); return f.lopende_frist || f.frist; })", tekster) == [
        "2027-01-11", "2027-02-03", True, "2027-01-05", "2026-12-14", None, None]      # 14. desember har vært
    datoer = ["2027-01-10", "2027-01-10T00:00", "2027-01-10T23:00:00Z", "2027-01-10T12:00:00+01:00", "snarest"]
    assert js("d.map(T.tilDato)", datoer) == ["2027-01-10"] * 4 + [None]


def test_samme_svar_som_python(js):
    """JavaScript-utgaven av beskrivelsen og kategorien skal gi det samme som den i scraper/."""
    # Tekster på 600 tegn er kuttet av Internship Norge, og det håndteres bare i Python.
    cache = json.loads((Path(__file__).parent.parent / "data" / "detaljcache.json").read_text(encoding="utf-8"))
    tekster = [t for rad in cache.values() for t in [(rad.get("detaljer") or {}).get("beskrivelse")
                                                     or (rad.get("detaljer") or {}).get("tekst")] if isinstance(t, str) and len(t) not in KUTTET_LENGDE][:150]
    fasit = [kort_beskrivelse(Annonse(tittel="Internship", selskap="Testfirma AS", sted="Oslo", kilde="t", url="u", tekst=t))
             for t in tekster]
    svar = js("""d.map((t) => T.kortBeskrivelse(t.split("\\n").map((l) => l.replace(/\\s+/g, " ").trim()).filter(Boolean),
              { tittel: "Internship", selskap: "Testfirma AS", sted: "Oslo" }))""", tekster)
    ulike = [(a, b) for a, b in zip(fasit, svar) if a != b]
    assert len(tekster) > 20 and not ulike, (len(ulike), len(tekster), ulike[:2])

    par = [("Finance Intern", None), ("Intern vikar", "Vikariat"), ("Revisorpraktikant", None), ("Controller", "Deltid"), ("X", "Praktik"),
           *[(t, s) for t, s, _ in KATEGORITILFELLER]]
    assert js("d.map(([t, s]) => T.finnKategori(t, s))", par) == [finn_kategori(*p) for p in par]
