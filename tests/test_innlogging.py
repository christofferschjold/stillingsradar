"""Nettlesertest av innloggingen: ekte docs/-filer i Chrome, men med en falsk Supabase.

Ingen ekte konto, passord eller nettkall. Hoppes over hvis Chrome ikke er installert.
Testserveren bytter ut Supabase-biblioteket med FALSK_SUPABASE og legger til et lite
skript (handlingene i testen) som fyller ut skjemaene og rapporterer hva som vises.
"""

import json
import queue
import re
import shutil
import subprocess
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parent.parent / "docs"
CHROME = next((c for c in (shutil.which("chrome"), shutil.which("google-chrome"),
                           r"C:\Program Files\Google\Chrome\Application\chrome.exe")
               if c and Path(c).exists()), None)

# Brukeren og passordene er oppdiktet. «kall» er loggen over hva siden ba Supabase om.
FALSK_SUPABASE = """
window.kall = [];
window.supabase = { createClient() {
  const bruker = { id: "u1", email: "test@example.com" };
  let lyttere = [];
  let okt = (localStorage.getItem("falsk-okt") || location.hash.includes("access_token")) ? { user: bruker } : null;
  if (location.hash.includes("access_token")) location.hash = "";
  const meld = (h) => lyttere.forEach((f) => f(h, okt));
  const svar = (data) => { const p = Promise.resolve({ data, error: null });
    for (const n of ["select", "order", "eq", "upsert", "delete", "insert"]) p[n] = (rad) => {
      if (n === "insert") kall.push(["insert", rad]);
      return svar(data); };
    return p; };
  return {
    functions: { invoke: async (navn, valg) => { kall.push(["invoke", navn, valg.body]); return window.falsktSvar; } },
    from: (tabell) => { kall.push(["from", tabell]); return svar([]); },
    auth: {
      getSession: async () => ({ data: { session: okt } }),
      onAuthStateChange: (f) => { lyttere.push(f); },
      signInWithPassword: async ({ email, password }) => {
        kall.push(["signIn", email]);
        if (password !== "riktig-passord") return { error: { code: "invalid_credentials" } };
        okt = { user: bruker }; localStorage.setItem("falsk-okt", "1"); meld("SIGNED_IN"); return { error: null };
      },
      signOut: async (valg) => { kall.push(["signOut", valg]); okt = null; localStorage.clear(); meld("SIGNED_OUT"); return { error: null }; },
      resetPasswordForEmail: async (epost, valg) => { kall.push(["reset", epost, valg]); return { error: null }; },
      updateUser: async (felt) => { kall.push(["updateUser", felt]); return { error: null }; },
    } };
} };
"""

# Klammene { } rundt gjør at navnene ikke kolliderer med funksjonene i app.js (f.eks. fyll).
HJELPERE = """
{
const $ = (id) => document.getElementById(id);
const vent = (ms = 300) => new Promise((r) => setTimeout(r, ms));
const synlig = (e) => e.getClientRects().length > 0;
const fyll = async (skjema, felter) => {
  for (const [n, v] of Object.entries(felter)) $(skjema).elements[n].value = v;
  $(skjema).requestSubmit(); await vent();
};
const bilde = () => ({
  side: synlig($("side")),
  skjema: [...document.querySelectorAll("form")].filter(synlig).map((f) => f.id),
  feil: [...document.querySelectorAll(".skjema-feil")].filter(synlig).map((f) => f.textContent).join(),
  info: synlig($("innlogging-info")) ? $("innlogging-info").textContent : "",
  melding: synlig($("melding")) ? $("melding").textContent : "",
  meny: synlig($("konto-meny")) ? $("konto-meny").innerText.split("\\n").map((l) => l.trim()).filter(Boolean) : null,
  kort: [...document.querySelectorAll(".kort")].filter(synlig).length,
});
window.addEventListener("load", async () => {
  if (window !== window.top) return;            // siden i rammen (iframe) skal ikke kjøre testen
  const ut = [];
  try { await vent(); await (async () => { HANDLINGER })(); } catch (f) { ut.push("FEIL: " + f); }
  await fetch("/resultat", { method: "POST", body: JSON.stringify({ ut, kall }) });
});
}
"""

ANNONSER = {"sist_oppdatert": "2026-12-07T13:00:00+01:00", "meta": {}, "annonser": [
    {"id": "a", "tittel": "Internship", "url": "https://a", "lopende_frist": True}]}


@pytest.fixture
def kjor_i_chrome(tmp_path):
    """Gir en funksjon som åpner siden, kjører handlingene og returnerer det de rapporterte."""
    if CHROME is None:
        pytest.skip("Chrome er ikke installert")
    handlinger = {"js": ""}
    resultater = queue.Queue()

    class Server(SimpleHTTPRequestHandler):
        def do_GET(self):
            sti = self.path.split("?")[0].lstrip("/") or "index.html"
            if sti == "index.html":
                html = (DOCS / sti).read_text(encoding="utf-8")
                html = re.sub(r'<script src="https://[^"]*supabase[^"]*">', '<script src="falsk.js">', html)
                html = re.sub(r'<link[^>]*https://fonts[^>]*>', "", html)
                data = html.replace("</body>", '<script src="handlinger.js"></script></body>')
            elif sti == "falsk.js":
                data = FALSK_SUPABASE
            elif sti == "handlinger.js":
                data = HJELPERE.replace("HANDLINGER", handlinger["js"])
            elif sti.startswith("jobs_"):
                data = json.dumps(ANNONSER)
            elif (DOCS / sti).is_file():
                data = (DOCS / sti).read_bytes()
            else:
                return self.send_error(404)
            data = data.encode("utf-8") if isinstance(data, str) else data
            self.send_response(200)
            self.send_header("Content-Type", self.guess_type(sti))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            resultater.put(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)        # port 0 = en ledig port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    adresse = f"http://127.0.0.1:{server.server_port}/"

    def kjor(js, hash_=""):
        handlinger["js"] = js
        chrome = subprocess.Popen(
            [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--remote-debugging-port=0",
             f"--user-data-dir={tmp_path / 'chrome'}", adresse + hash_],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            svar = resultater.get(timeout=40)
        finally:
            chrome.kill()
            chrome.wait()
        return svar["ut"], svar["kall"]

    kjor.adresse = adresse
    yield kjor
    server.shutdown()


def test_innlogging_feil_passord_riktig_passord_og_utlogging(kjor_i_chrome):
    (start, feil, inne, ute), kall = kjor_i_chrome("""
        ut.push(bilde());
        await fyll("logg-inn-skjema", { epost: "test@example.com", passord: "galt" }); ut.push(bilde());
        await fyll("logg-inn-skjema", { passord: "riktig-passord" }); ut.push(bilde());
        $("konto-knapp").click(); $("logg-ut").click(); await vent(); ut.push(bilde());
    """)
    assert start["skjema"] == ["logg-inn-skjema"] and not start["side"] and start["feil"] == ""
    assert feil["feil"] == "Feil e-post eller passord. Prøv igjen." and not feil["side"]
    assert inne["side"] and inne["skjema"] == [] and inne["kort"] == 1
    assert inne["meny"] is None                                  # menyen er lukket til den åpnes
    assert not ute["side"] and ute["skjema"] == ["logg-inn-skjema"]
    assert ["signOut", {"scope": "local"}] in kall              # mobilen forblir innlogget
    assert kall[0][0] == "signIn"                                # ingen databasekall før innlogging


def test_okten_huskes_og_passordet_lagres_ikke(kjor_i_chrome):
    # Siden åpnes på nytt i en ramme (iframe), som deler localStorage med den første.
    (lagret, paa_nytt), _ = kjor_i_chrome("""
        await fyll("logg-inn-skjema", { epost: "test@example.com", passord: "riktig-passord" });
        ut.push(JSON.stringify({ ...localStorage }) + $("logg-inn-skjema").elements.passord.value);
        const ramme = document.createElement("iframe"); ramme.src = "/"; document.body.append(ramme);
        await new Promise((r) => { ramme.onload = r; }); await vent(800);
        const d = ramme.contentDocument;
        ut.push({ side: !d.getElementById("side").hidden, innlogging: !d.getElementById("innlogging").hidden });
    """)
    assert "riktig-passord" not in lagret
    assert paa_nytt == {"side": True, "innlogging": False}


def test_glemt_passord_sender_lenke_tilbake_til_siden(kjor_i_chrome):
    (glemt, sendt), kall = kjor_i_chrome("""
        $("til-glemt").click(); ut.push(bilde());
        await fyll("glemt-skjema", { epost: "test@example.com" }); ut.push(bilde());
    """, "#kobenhavn")
    assert glemt["skjema"] == ["glemt-skjema"]
    assert "test@example.com" in sendt["info"] and sendt["skjema"] == ["logg-inn-skjema"]
    assert kall == [["reset", "test@example.com", {"redirectTo": kjor_i_chrome.adresse}]]


def test_lenken_i_eposten_viser_skjema_for_nytt_passord(kjor_i_chrome):
    (start, kort, ulike, lagret), kall = kjor_i_chrome("""
        ut.push(bilde());
        await fyll("nytt-passord-skjema", { passord: "kort", gjenta: "kort" }); ut.push(bilde());
        await fyll("nytt-passord-skjema", { passord: "oppdiktet-1", gjenta: "oppdiktet-2" }); ut.push(bilde());
        await fyll("nytt-passord-skjema", { passord: "oppdiktet-1", gjenta: "oppdiktet-1" }); ut.push(bilde());
    """, "#access_token=x&type=recovery")
    assert start["skjema"] == ["nytt-passord-skjema"] and not start["side"]
    assert kort["feil"] == "Passordet må ha minst 8 tegn."
    assert ulike["feil"] == "Passordene er ikke like."
    assert lagret["side"] and lagret["melding"] == "Passordet er lagret."
    assert [k for k in kall if k[0] == "updateUser"] == [["updateUser", {"password": "oppdiktet-1"}]]


def test_utlopt_lenke_gir_forklaring(kjor_i_chrome):
    (start, adresse), _ = kjor_i_chrome("ut.push(bilde(), location.hash);",
                                        "#error=access_denied&error_code=otp_expired")
    assert start["skjema"] == ["logg-inn-skjema"] and "utløpt" in start["feil"]
    assert adresse == ""


def test_bytt_passord_fra_menyen(kjor_i_chrome):
    (apen, byttet), kall = kjor_i_chrome("""
        await fyll("logg-inn-skjema", { epost: "test@example.com", passord: "riktig-passord" });
        $("konto-knapp").click(); $("bytt-passord-knapp").click(); ut.push(bilde());
        await fyll("bytt-passord-skjema", { passord: "oppdiktet-1", gjenta: "oppdiktet-1" }); ut.push(bilde());
    """)
    assert apen["skjema"] == ["bytt-passord-skjema"] and apen["meny"] is None
    assert byttet["skjema"] == [] and byttet["melding"] == "Passordet er byttet."
    assert ["updateUser", {"password": "oppdiktet-1"}] in kall


def test_brukermenyen_aapnes_og_lukkes(kjor_i_chrome):
    (apen, utenfor, igjen, escape, fokus, knapp), _ = kjor_i_chrome("""
        await fyll("logg-inn-skjema", { epost: "test@example.com", passord: "riktig-passord" });
        const meny = () => [bilde().meny, $("konto-knapp").getAttribute("aria-expanded")];
        $("konto-knapp").click(); ut.push(meny());
        document.querySelector(".banner h1").click(); ut.push(meny());
        $("konto-knapp").click(); ut.push(meny());
        document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })); ut.push(meny());
        ut.push(document.activeElement.id);
        $("konto-knapp").click(); $("konto-knapp").click(); ut.push(meny());
    """)
    innhold = ["test@example.com", "Bytt passord", "Logg ut"]
    assert apen == igjen == [innhold, "true"]
    assert utenfor == escape == knapp == [None, "false"]
    assert fokus == "konto-knapp"                                # Escape gir fokus tilbake til knappen


def test_bare_offentlig_nokkel_og_ingen_epostlenke():
    config = (DOCS / "config.js").read_text(encoding="utf-8")
    assert re.search(r'supabaseAnonKey: "sb_publishable_', config)
    assert "signInWithOtp" not in (DOCS / "app.js").read_text(encoding="utf-8")
    assert "signUp(" not in (DOCS / "app.js").read_text(encoding="utf-8")


def test_filter_paa_stillingstype(kjor_i_chrome):
    """Filteret styrer hvilke aktuelle annonser som vises, huskes, og gjelder begge byene."""
    (alle, deltid, internship, kbh, lagret, valgt), _ = kjor_i_chrome("""
        const jobb = (id, by, tittel, stillingstype, kategori) => ({ id, by, tittel, stillingstype, kategori,
          selskap: "Falsk AS", frist: null, relevans: 1, url: "https://example.com/" + id });
        const data = { "jobs_oslo.json": [jobb("a", "oslo", "Vikar i regnskap", "Vikariat", "deltid"),
                                          jobb("b", "oslo", "Summer analyst", "Sommerjobb", "internship"),
                                          jobb("c", "oslo", "Finance Intern", null, undefined)],
                       "jobs_kobenhavn.json": [jobb("d", "kobenhavn", "Student Assistant", "Studiejobb", "deltid"),
                                               jobb("e", "kobenhavn", "Praktikant", "Praktik", "internship")] };
        const ekte = window.fetch;
        window.fetch = async (u, v) => data[u] ? { ok: true, json: async () => ({ annonser: data[u], meta: {} }) } : ekte(u, v);
        const status = () => ([...document.querySelectorAll("#liste-aktuelle h3")].map((h) => h.textContent).sort());
        const filter = (f) => document.querySelector(`[data-filter=${f}]`).click();
        await fyll("logg-inn-skjema", { epost: "test@example.com", passord: "riktig-passord" });
        ut.push(status());
        filter("deltid"); ut.push(status());
        filter("internship"); ut.push(status());
        document.querySelector("[data-by=kobenhavn]").click(); await vent(); ut.push(status());
        ut.push(localStorage.getItem("stillingsradar.filter.v1"));
        ut.push([...document.querySelectorAll(".filter-knapp[aria-pressed=true]")].map((k) => k.textContent));
    """)
    assert alle == ["Finance Intern", "Summer analyst", "Vikar i regnskap"]
    assert deltid == ["Vikar i regnskap"]
    assert internship == ["Finance Intern", "Summer analyst"]      # også uten kategori i fila
    assert kbh == ["Praktikant"]
    assert lagret == "internship" and valgt == ["Internships"]


def test_epostvarsel_sjekk_frist_og_lenke_til_arbeidsgiver(kjor_i_chrome):
    """E-poststillinger: «Sjekk frist» uten frist, og «Se annonse hos arbeidsgiver» når den ble funnet."""
    (kortene,), _ = kjor_i_chrome("""
        const data = { "jobs_oslo.json": [
          { id: "a", tittel: "Summer Analyst", selskap: "Eksempel ASA", kilde: "LinkedIn (e-postvarsel)",
            url: "https://www.linkedin.com/jobs/view/1", frist: "2099-01-15", relevans: 1,
            detaljer_url: "https://eksempel.no/karriere/1", detaljer_kilde: "Arbeidsgiverens nettside", sjekk_frist: false },
          { id: "b", tittel: "Økonomiassistent", selskap: "Eksempel AS", kilde: "FINN (e-postvarsel)",
            url: "https://www.finn.no/job/ad/2", frist: null, relevans: 1,
            detaljer_url: null, detaljer_kilde: null, sjekk_frist: true }] };
        const ekte = window.fetch;
        window.fetch = async (u, v) => data[u] ? { ok: true, json: async () => ({ annonser: data[u], meta: {} }) } : ekte(u, v);
        await fyll("logg-inn-skjema", { epost: "test@example.com", passord: "riktig-passord" });
        ut.push([...document.querySelectorAll("#liste-aktuelle .kort")].map((k) => ({
          tittel: k.querySelector("h3").textContent,
          merker: [...k.querySelectorAll(".merke")].map((m) => [m.textContent, m.className]),
          lenker: [...k.querySelectorAll(".kort-bunn a")].map((a) => [a.textContent, a.href, a.className]) })));
    """)
    analyst = next(k for k in kortene if k["tittel"] == "Summer Analyst")
    assiststent = next(k for k in kortene if k["tittel"] == "Økonomiassistent")
    assert analyst["lenker"] == [
        ["Se annonse hos arbeidsgiver", "https://eksempel.no/karriere/1", "se-annonse knapp glass glass-lys"],
        ["Se annonse", "https://www.linkedin.com/jobs/view/1", "se-annonse knapp glass glass-lys glass-hoved"]]
    assert not any(m[0] == "Sjekk frist" for m in analyst["merker"])
    assert ["Sjekk frist", "merke merke-sjekk"] in assiststent["merker"]     # samme stil som «Sjekk krav»
    assert [l[0] for l in assiststent["lenker"]] == ["Se annonse"]


def test_alle_knapper_og_felt_har_glass_stilen():
    """Designregelen i CLAUDE.md: nye knapper og felt skal bruke den felles glass-stilen."""
    from bs4 import BeautifulSoup
    side = BeautifulSoup((DOCS / "index.html").read_text(encoding="utf-8"), "lxml")
    for e in side.select("button, select, summary, input, textarea"):
        if e.has_attr("hidden") or e.get("type") == "radio":
            continue
        klasser = set(e.get("class", []))
        inne_i_glass = "segment-knapp" in klasser or e.find_parent(class_="glass")
        assert "glass" in klasser or inne_i_glass, e


LOGG_INN = 'await fyll("logg-inn-skjema", { epost: "test@example.com", passord: "riktig-passord" });'
VERDIER = """const verdier = () => Object.fromEntries(["tittel","selskap","url","frist","fristtype","sted","oppstart",
  "stillingstype","kategori","omrade","kort_beskrivelse"].map((n) => [n, $("legg-til-skjema").elements[n].value]));"""


def test_legg_til_henter_fyller_ut_og_lagrer(kjor_i_chrome):
    ut, kall = kjor_i_chrome(LOGG_INN + VERDIER + """
        $("legg-til-knapp").click(); ut.push(bilde().skjema);
        await fyll("hent-skjema", { url: "ikke en lenke" }); ut.push(bilde().feil);
        window.falsktSvar = { data: { hentet: true, felt: { tittel: "Controller-vikar", selskap: "Testfirma AS", sted: "Oslo",
          frist: "2027-01-10", lopende_frist: false, oppstart: null, stillingstype: "Vikariat", omrade: "Økonomi og regnskap",
          kategori: "deltid", kort_beskrivelse: "Følge opp budsjett." } }, error: null };
        await fyll("hent-skjema", { url: "https://example.com/jobb" });
        ut.push(bilde().skjema, verdier(), $("legg-til-info").textContent);
        $("legg-til-skjema").elements.oppstart.value = "Januar 2027";
        $("legg-til-skjema").requestSubmit(); await vent(); ut.push(bilde().skjema);
    """)
    steg1, feil, steg2, felt, info, etter = ut
    assert steg1 == ["hent-skjema"] and "https://" in feil
    assert steg2 == ["legg-til-skjema"]
    assert felt["tittel"] == "Controller-vikar" and felt["frist"] == "2027-01-10" and felt["kategori"] == "deltid"
    assert felt["oppstart"] == "" and info == "Fant ikke oppstart. Se over feltene før du lagrer."
    assert etter == []                                                   # vinduet er lukket
    assert [k for k in kall if k[0] == "invoke"] == [["invoke", "hent-annonse", {"url": "https://example.com/jobb"}]]
    rad = next(k[1] for k in kall if k[0] == "insert")
    assert rad["oppstart"] == "Januar 2027" and rad["omrade"] == "Økonomi og regnskap" and rad["by"] == "oslo"


def test_legg_til_naar_siden_ikke_kan_hentes(kjor_i_chrome):
    """LinkedIn, FINN, nettfeil: skjemaet vises tomt med lenken og en beskjed."""
    ut, _ = kjor_i_chrome(LOGG_INN + VERDIER + """
        for (const svar of [{ data: { hentet: false, beskjed: "Annonser fra LinkedIn hentes ikke automatisk. Fyll ut feltene selv." }, error: null },
                            { data: null, error: new Error("nede") }]) {
          window.falsktSvar = svar; $("legg-til-knapp").click();
          await fyll("hent-skjema", { url: "https://www.linkedin.com/jobs/view/1" });
          ut.push($("legg-til-info").textContent, verdier());
          $("legg-til").close();
        }
    """)
    assert "LinkedIn" in ut[0] and "Kunne ikke hente" in ut[2]
    for felt in (ut[1], ut[3]):
        assert felt.pop("url") == "https://www.linkedin.com/jobs/view/1"
        assert felt.pop("fristtype") == "dato" and not any(felt.values())


def test_kategorien_er_lik_i_python_og_paa_siden(kjor_i_chrome):
    """kategoriAv i app.js gir samme svar som scraper/kategori.py, også for stillinger uten (gyldig) kategori."""
    from tests.test_filtrering import KATEGORITILFELLER
    (svar, ugyldig), _ = kjor_i_chrome(
        "ut.push(" + json.dumps([t[:2] for t in KATEGORITILFELLER])
        + """.map(([tittel, stillingstype]) => kategoriAv({ tittel, stillingstype })));
        ut.push(kategoriAv({ tittel: "Summer Associate", kategori: "noe annet" }));""")
    assert svar == [k for _, _, k in KATEGORITILFELLER] and ugyldig == "internship"


def test_filteret_deler_de_ekte_annonsene_i_to(kjor_i_chrome):
    """Med annonsene som ligger på siden nå: «Alle» = «Deltidsstillinger» + «Internships» i begge byene."""
    filer = {f"jobs_{by}.json": json.loads((DOCS / f"jobs_{by}.json").read_text(encoding="utf-8"))
             for by in ("oslo", "kobenhavn")}
    for d in filer.values():                         # uten frister, så testen ikke avhenger av dagens dato
        for a in d["annonser"]:
            a["frist"] = None
    resultat, _ = kjor_i_chrome("const data = " + json.dumps(filer) + """;
        const ekte = window.fetch;
        window.fetch = async (u, v) => data[u] ? { ok: true, json: async () => data[u] } : ekte(u, v);
        const titler = () => [...document.querySelectorAll("#liste-aktuelle h3")].map((h) => h.textContent).sort();
        await fyll("logg-inn-skjema", { epost: "test@example.com", passord: "riktig-passord" });
        for (const by of ["oslo", "kobenhavn"]) {
          document.querySelector(`[data-by=${by}]`).click(); await vent();
          const r = {};
          for (const f of ["alle", "deltid", "internship"]) {
            document.querySelector(`[data-filter=${f}]`).click(); r[f] = titler();
          }
          ut.push(r);
        }""")
    for (navn, d), r in zip(filer.items(), resultat):
        assert len(r["alle"]) == len(d["annonser"]), navn
        assert sorted(r["deltid"] + r["internship"]) == r["alle"], navn
        for f in ("deltid", "internship"):
            assert r[f] == sorted((a["tittel"] for a in d["annonser"] if a["kategori"] == f),
                                  key=lambda s: s.encode("utf-16-be")), (navn, f)
