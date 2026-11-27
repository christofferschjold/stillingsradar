// Stillingsradar – nettsiden.
// Henter jobs.json, sorterer, lager annonsekortene og håndterer hake (✓) og kryss (✗).
"use strict";

const TIDSSONE = "Europe/Oslo";
const MANEDER = ["januar", "februar", "mars", "april", "mai", "juni", "juli",
                 "august", "september", "oktober", "november", "desember"];
const TIME = 60 * 60 * 1000;
const DOGN = 24 * TIME;
const HASTER = 7 * DOGN;              // frist innen 7 dager -> øverst
const NYTT_BESOK_ETTER = 30 * 60 * 1000;   // pause som regnes som et nytt besøk (for «Ny»)


// ================================================================ Tid i Oslo
// Nettleseren kan stå i en annen tidssone, så all visning regnes om til Europe/Oslo.

const osloFormat = new Intl.DateTimeFormat("en-GB", {
  timeZone: TIDSSONE, year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});

/** Klokkeslett (ms siden 1970) -> {aar, mnd, dag, time, min} i Oslo. */
function osloDeler(ms) {
  const d = {};
  for (const del of osloFormat.formatToParts(new Date(ms))) d[del.type] = del.value;
  return { aar: +d.year, mnd: +d.month, dag: +d.day, time: +d.hour, min: +d.minute };
}

/** Dato og klokkeslett i Oslo -> ms. Justerer for vinter-/sommertid. */
function osloTilMs(aar, mnd, dag, time, min) {
  const onsket = Date.UTC(aar, mnd - 1, dag, time, min);
  let ms = onsket;
  for (let i = 0; i < 2; i++) {          // to runder holder også rundt bytte av sommertid
    const d = osloDeler(ms);
    ms += onsket - Date.UTC(d.aar, d.mnd - 1, d.dag, d.time, d.min);
  }
  return ms;
}

/** Fristen fra jobs.json -> {ms, harKlokke}. «2026-12-21» (bare dato) regnes som kl. 23:59. */
function lesFrist(frist) {
  if (!frist) return null;
  if (/^\d{4}-\d{2}-\d{2}$/.test(frist)) {
    const [aar, mnd, dag] = frist.split("-").map(Number);
    return { ms: osloTilMs(aar, mnd, dag, 23, 59), harKlokke: false };
  }
  const ms = Date.parse(frist);
  return Number.isNaN(ms) ? null : { ms, harKlokke: true };
}

const tosifret = (n) => String(n).padStart(2, "0");

/** «21. desember 2026, kl. 12:00» (eller uten klokkeslett). */
function visDato(ms, medKlokke) {
  const d = osloDeler(ms);
  const dato = `${d.dag}. ${MANEDER[d.mnd - 1]} ${d.aar}`;
  return medKlokke ? `${dato}, kl. ${tosifret(d.time)}:${tosifret(d.min)}` : dato;
}

/** Dagnummer for kalenderdagen i Oslo (for å telle kalenderdager). */
function dagnummer(ms) {
  const d = osloDeler(ms);
  return Date.UTC(d.aar, d.mnd - 1, d.dag) / DOGN;
}

/** Nedtelling: under 24 timer «I dag/I morgen, kl. 12:00», ellers «3 dager igjen». */
function nedtelling(frist, naa) {
  const f = lesFrist(frist);
  if (!f) return null;
  const igjen = f.ms - naa;
  const dager = dagnummer(f.ms) - dagnummer(naa);
  if (igjen < 0) return { tekst: "Fristen har gått ut", niva: "noytral" };

  let tekst;
  if (igjen < DOGN) {
    const dag = dager <= 0 ? "I dag" : "I morgen";
    const d = osloDeler(f.ms);
    tekst = f.harKlokke ? `${dag}, kl. ${tosifret(d.time)}:${tosifret(d.min)}` : dag;
  } else {
    tekst = dager === 1 ? "1 dag igjen" : `${dager} dager igjen`;
  }
  const niva = dager <= 2 ? "rod" : dager <= 7 ? "oransje" : "noytral";
  return { tekst, niva };
}


// ================================================================ Sortering
// Samme regel som scraper/behandling.py, men regnet fra «nå» når siden åpnes:
// 0: frist innen 7 dager, 1: løpende frist, 2: øvrige frister, 3: ingen frist.

function sorteringsnokkel(a, naa) {
  if (a.lopende_frist) return [1, 0, -a.relevans];
  const f = lesFrist(a.frist);
  if (!f) return [3, 0, -a.relevans];
  return [f.ms - naa <= HASTER ? 0 : 2, f.ms, -a.relevans];
}

function sammenlignFrist(x, y, naa) {
  const a = sorteringsnokkel(x, naa), b = sorteringsnokkel(y, naa);
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] - b[i];
  return 0;
}

/** «frist» (standard) eller «nyeste» (sist funnet først; ved likhet etter frist). */
function sorter(annonser, naa, maate = "frist") {
  const forstSett = (a) => Date.parse(a.forst_sett) || 0;
  return [...annonser].sort((x, y) =>
    (maate === "nyeste" ? forstSett(y) - forstSett(x) : 0) || sammenlignFrist(x, y, naa));
}

// Valget i «Sorter etter» huskes per enhet.
const SORTERING_NOKKEL = "stillingsradar.sortering.v1";

function lesSortering() {
  try { return localStorage.getItem(SORTERING_NOKKEL) === "nyeste" ? "nyeste" : "frist"; }
  catch { return "frist"; }
}

function lagreSortering(maate) {
  try { localStorage.setItem(SORTERING_NOKKEL, maate); } catch { /* ignoreres */ }
}


// ================================================================ Lagring av ✓ og ✗
// FASE 7: lagres i localStorage (bare denne nettleseren).
// Formen er den samme som Supabase-tabellen job_status, så i fase 8 byttes bare
// innholdet i Lager ut:  { <job_id>: { status: "sokt" | "krysset_ut", job: {...}, updated_at } }

const Lager = {
  NOKKEL: "stillingsradar.status.v1",

  _les() {
    try { return JSON.parse(localStorage.getItem(this.NOKKEL)) || {}; }
    catch { return {}; }
  },
  _skriv(alle) {
    try { localStorage.setItem(this.NOKKEL, JSON.stringify(alle)); }
    catch { /* f.eks. privat vindu: avhukingen huskes da ikke */ }
  },

  async hentAlle() { return this._les(); },

  async sett(id, status, job) {
    const alle = this._les();
    alle[id] = { status, job, updated_at: new Date().toISOString() };
    this._skriv(alle);
  },

  async fjern(id) {
    const alle = this._les();
    delete alle[id];
    this._skriv(alle);
  },
};


// ================================================================ «Ny» siden forrige besøk
// Huskes per enhet. Et nytt besøk er når det har gått mer enn 30 minutter siden sist,
// så «Ny» ikke forsvinner bare fordi siden lastes inn på nytt.

function forrigeBesok(naa, by) {
  const NOKKEL = `stillingsradar.besok.v1.${by}`;     // egne besøk per by
  try {
    const b = JSON.parse(localStorage.getItem(NOKKEL)) || {};
    if (!b.siste || naa - b.siste > NYTT_BESOK_ETTER) b.forrige = b.siste ?? null;
    b.siste = naa;
    localStorage.setItem(NOKKEL, JSON.stringify(b));
    return b.forrige ?? null;
  } catch {
    return null;
  }
}


// ================================================================ Bygging av kort

/** Lager et HTML-element. Tekst settes med textContent, så innhold fra kildene aldri tolkes som HTML. */
function el(tag, egenskaper = {}, ...barn) {
  const e = document.createElement(tag);
  for (const [navn, verdi] of Object.entries(egenskaper)) {
    if (navn === "class") e.className = verdi;
    else if (navn === "text") e.textContent = verdi;
    else e.setAttribute(navn, verdi);
  }
  for (const b of barn) if (b) e.append(b);
  return e;
}

const IKKE_OPPGITT = "Ikke oppgitt";

// SVG-ikoner med avrundede streker (samme tegning som Lucide-ikonene «check» og «x»).
// stroke="currentColor" gjør at ikonet får tekstfargen til knappen (grønn/rød ved hover).
const IKONER = {
  hake: ["M20 6 9 17l-5-5"],
  kryss: ["M18 6 6 18", "m6 6 12 12"],
};

function ikon(navn) {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  for (const [k, v] of Object.entries({
    viewBox: "0 0 24 24", width: "18", height: "18", fill: "none", stroke: "currentColor",
    "stroke-width": "2.5", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true",
  })) svg.setAttribute(k, v);
  for (const d of IKONER[navn]) {
    const sti = document.createElementNS(NS, "path");
    sti.setAttribute("d", d);
    svg.append(sti);
  }
  return svg;
}

/** Ett faktafelt: liten etikett over verdien. */
function fakt(navn, verdi) {
  const dd = el("dd", { text: verdi || IKKE_OPPGITT });
  if (!verdi) dd.classList.add("mangler");
  return el("div", { class: "fakt" }, el("dt", { text: navn }), dd);
}

function fristTekst(a) {
  if (a.lopende_frist) return "Løpende – søk snarest";
  const f = lesFrist(a.frist);
  return f ? visDato(f.ms, f.harKlokke) : null;
}

function lagKort(a, status, { naa, forrige }) {
  const merker = el("div", { class: "merker" });
  if (forrige && a.forst_sett && Date.parse(a.forst_sett) > forrige) {
    merker.append(el("span", { class: "merke merke-ny", text: "Ny" }));
  }
  if (a.lopende_frist) merker.append(el("span", { class: "merke merke-snarest", text: "Søk snarest" }));
  if (a.sjekk_krav) merker.append(el("span", { class: "merke merke-sjekk", text: "Sjekk krav" }));

  const hake = el("button", {
    class: "firkant hake", type: "button",
    "aria-pressed": String(status === "sokt"),
    "aria-label": status === "sokt" ? "Angre «søkt»" : "Merk som søkt",
    title: status === "sokt" ? "Angre «søkt»" : "Merk som søkt",
  }, ikon("hake"));
  const kryss = el("button", {
    class: "firkant kryss", type: "button",
    "aria-pressed": String(status === "krysset_ut"),
    "aria-label": status === "krysset_ut" ? "Angre «krysset ut»" : "Kryss ut",
    title: status === "krysset_ut" ? "Angre «krysset ut»" : "Kryss ut",
  }, ikon("kryss"));
  // Klikk på samme knapp som allerede er valgt, angrer.
  hake.addEventListener("click", () => endreStatus(a, status === "sokt" ? null : "sokt"));
  kryss.addEventListener("click", () => endreStatus(a, status === "krysset_ut" ? null : "krysset_ut"));

  // Faktafeltene ligger i to små kolonner. Kilden står som liten tekst nederst.
  const fakta = el("dl", { class: "fakta" });
  for (const [navn, verdi] of [
    ["Stillingstype", a.stillingstype], ["Område", a.omrade], ["Sted", a.sted],
    ["Oppstart", a.oppstart], ["Søknadsfrist", fristTekst(a)],
  ]) fakta.append(fakt(navn, verdi));

  const bunn = el("div", { class: "kort-bunn" });
  const nt = a.lopende_frist ? null : nedtelling(a.frist, naa);
  if (nt) bunn.append(el("span", { class: `nedtelling ${nt.niva}`, text: nt.tekst }));
  // Bare vanlige nettadresser blir lenker.
  if (/^https?:\/\//i.test(a.url || "")) {
    bunn.append(el("a", { class: "se-annonse", href: a.url, target: "_blank",
                          rel: "noopener noreferrer", text: "Se annonse" }));
  }

  return el("article", { class: "kort" },
    el("div", { class: "kort-topp" },
      el("div", { class: "kort-hode" },
        merker,
        el("h3", { text: a.tittel }),
        el("p", { class: "selskap", text: a.selskap || IKKE_OPPGITT })),
      el("div", { class: "knapper" }, hake, kryss)),
    fakta,
    bunn);
}


// ================================================================ Tegning av siden

let tilstand = { by: "oslo", annonser: [], statuser: {}, sistOppdatert: null, forrige: null, sortering: "frist" };

function tegn() {
  const naa = Date.now();
  const iJobs = new Map(tilstand.annonser.map((a) => [a.id, a]));
  const aktuelle = [], sokt = [], krysset = [];

  for (const a of tilstand.annonser) {
    if (!tilstand.statuser[a.id]) aktuelle.push(a);
  }
  // Søkt og krysset ut: nyeste data fra jobs.json hvis annonsen fortsatt finnes,
  // ellers øyeblikksbildet som ble lagret ved avhukingen. Bare den valgte byen vises.
  for (const [id, rad] of Object.entries(tilstand.statuser)) {
    if ((rad.job?.by || "oslo") !== tilstand.by) continue;
    const a = iJobs.get(id) || rad.job;
    if (!a) continue;
    (rad.status === "sokt" ? sokt : krysset).push(a);
  }

  const valg = { naa, forrige: tilstand.forrige };
  const maate = tilstand.sortering;
  fyll("aktuelle", sorter(aktuelle, naa, maate), null, valg, "Ingen aktuelle annonser akkurat nå.");
  fyll("sokt", sorter(sokt, naa, maate), "sokt", valg, "Du har ikke huket av noen annonser som søkt ennå.");
  fyll("krysset", sorter(krysset, naa, maate), "krysset_ut", valg, "Ingen annonser er krysset ut.");

  document.getElementById("antall-aktuelle").textContent =
    `${aktuelle.length} aktuelle ${aktuelle.length === 1 ? "annonse" : "annonser"}`;
}

function fyll(navn, annonser, status, valg, tomTekst) {
  const liste = document.getElementById(`liste-${navn}`);
  liste.replaceChildren(...(annonser.length
    ? annonser.map((a) => lagKort(a, status, valg))
    : [el("p", { class: "tom", text: tomTekst })]));
  document.getElementById(`teller-${navn}`).textContent = `(${annonser.length})`;
}

async function endreStatus(annonse, nyStatus) {
  // Byen lagres i øyeblikksbildet, så «Søkt» og «Krysset ut» kan vises per by.
  if (nyStatus) await Lager.sett(annonse.id, nyStatus, { ...annonse, by: tilstand.by });
  else await Lager.fjern(annonse.id);
  tilstand.statuser = await Lager.hentAlle();
  tegn();
}

/** Melding over lista. type «feil» (rød) eller «info» (blågrønn). Tom tekst skjuler den. */
function visMelding(tekst, type = "feil") {
  const m = document.getElementById("melding");
  m.textContent = tekst || "";
  m.className = type === "info" ? "melding info" : "melding";
  m.hidden = !tekst;
}


// ================================================================ Byer
// Samme oppsett som scraper/byer.py. Hver by har sin egen datafil.

// bilde: bannerbildet i docs/img/. bredde/hoyde er bildets egne mål, så banneret får
// riktig høyde-bredde-forhold allerede før bildet er lastet (ingen hopp på siden).
// encodeURI: filnavnet «københavn.jpg» har ø, som må kodes i en nettadresse.
const BYER = {
  oslo: { navn: "Oslo", fil: "jobs_oslo.json",
          bilde: { src: "img/oslo.png", bredde: 2172, hoyde: 724 } },
  kobenhavn: {
    navn: "København", fil: "jobs_kobenhavn.json",
    bilde: { src: encodeURI("img/københavn.jpg"), bredde: 2231, hoyde: 464 },
    underArbeid: "København-delen er under arbeid. Kildene legges til senere.",
  },
};

/** Bytter bannerbildet til byens bilde. */
function visBannerbilde(by) {
  const { src, bredde, hoyde } = BYER[by].bilde;
  const bilde = document.getElementById("banner-bilde");
  if (bilde.getAttribute("src") === src) return;
  bilde.width = bredde;            // settes før src, så høyden stemmer med en gang
  bilde.height = hoyde;
  bilde.src = src;
}

/** Laster de andre byenes bilder i bakgrunnen, så byttet går raskt. */
function forhandslastBilder() {
  for (const { bilde } of Object.values(BYER)) new Image().src = bilde.src;
}
const BY_NOKKEL = "stillingsradar.by.v1";

/** Byen i adressen (#oslo / #kobenhavn), ellers null. */
function byFraAdresse() {
  const by = decodeURIComponent(location.hash.slice(1));
  return BYER[by] ? by : null;
}

/** Adressen først (bokmerker), så sist valgte by på denne enheten, ellers Oslo. */
function startBy() {
  let lagret = null;
  try { lagret = localStorage.getItem(BY_NOKKEL); } catch { /* ignoreres */ }
  return byFraAdresse() || (BYER[lagret] ? lagret : "oslo");
}

async function velgBy(by) {
  tilstand.by = by;
  try { localStorage.setItem(BY_NOKKEL, by); } catch { /* ignoreres */ }
  // replaceState endrer adressen uten å laste siden på nytt.
  if (location.hash !== `#${by}`) history.replaceState(null, "", `#${by}`);
  for (const k of document.querySelectorAll(".by-knapp")) {
    k.setAttribute("aria-pressed", String(k.dataset.by === by));
  }
  visBannerbilde(by);
  tilstand.forrige = forrigeBesok(Date.now(), by);
  await lastAnnonser(by);
  tegn();
}

async function lastAnnonser(by) {
  const oppsett = BYER[by];
  tilstand.annonser = [];
  tilstand.sistOppdatert = null;
  visMelding(oppsett.underArbeid || "", "info");
  try {
    // no-cache: spør alltid serveren om fila er endret, så vi ikke viser gamle annonser.
    const svar = await fetch(oppsett.fil, { cache: "no-cache" });
    if (!svar.ok) throw new Error(`HTTP ${svar.status}`);
    const data = await svar.json();
    if (tilstand.by !== by) return;          // brukeren har byttet by mens vi ventet
    tilstand.annonser = data.annonser || [];
    tilstand.sistOppdatert = data.sist_oppdatert;
  } catch (feil) {
    if (!oppsett.underArbeid) visMelding("Kunne ikke laste annonsene. Prøv å laste siden på nytt.");
    console.error(feil);
  }
  const sist = Date.parse(tilstand.sistOppdatert);
  document.getElementById("sist-oppdatert").textContent =
    Number.isNaN(sist) ? "Sist oppdatert: Ikke oppgitt" : `Sist oppdatert: ${visDato(sist, true)}`;
}


// ================================================================ Oppstart

async function start() {
  // Nedtrekksmenyen «Sorter etter»: start med det som er lagret, sorter på nytt ved endring.
  const meny = document.getElementById("sortering");
  tilstand.sortering = lesSortering();
  meny.value = tilstand.sortering;
  meny.addEventListener("change", () => {
    tilstand.sortering = meny.value;
    lagreSortering(meny.value);
    tegn();
  });

  // Byknappene og adressen (#oslo / #kobenhavn).
  for (const knapp of document.querySelectorAll(".by-knapp")) {
    knapp.addEventListener("click", () => { if (knapp.dataset.by !== tilstand.by) velgBy(knapp.dataset.by); });
  }
  window.addEventListener("hashchange", () => {
    const by = byFraAdresse();
    if (by && by !== tilstand.by) velgBy(by);
  });

  tilstand.statuser = await Lager.hentAlle();
  await velgBy(startBy());
  forhandslastBilder();
  // Tegn på nytt hvert 5. minutt, så nedtellingen og «innen 7 dager» holder seg riktige.
  setInterval(tegn, 5 * 60 * 1000);
}

start();
