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

/** Når annonsen ble lagt ut (ms): kildens publiseringsdato, ellers «først sett».
 *  For stillinger du har lagt til selv: tidspunktet du la dem inn. */
function lagtUtMs(a) {
  if (!a.manuell && /^\d{4}-\d{2}-\d{2}/.test(a.publisert || "")) {
    const [aar, mnd, dag] = a.publisert.slice(0, 10).split("-").map(Number);
    return osloTilMs(aar, mnd, dag, 12, 0);       // midt på dagen: bare datoen er kjent
  }
  return Date.parse(a.forst_sett) || 0;
}

/** «Lagt ut i dag», «Lagt ut i går» eller «Lagt ut for 5 dager siden» (kalenderdager i Oslo). */
function lagtUtTekst(a, naa) {
  const ms = lagtUtMs(a);
  if (!ms) return null;
  const dager = Math.max(0, dagnummer(naa) - dagnummer(ms));
  if (dager === 0) return "Lagt ut i dag";
  if (dager === 1) return "Lagt ut i går";
  return `Lagt ut for ${dager} dager siden`;
}

/** «frist» (standard) eller «nyeste» (sist lagt ut først; ved samme dag etter frist). */
function sorter(annonser, naa, maate = "frist") {
  if (maate === "nyeste") {
    return [...annonser].sort((x, y) =>
      (dagnummer(lagtUtMs(y)) - dagnummer(lagtUtMs(x))) || (lagtUtMs(y) - lagtUtMs(x))
      || sammenlignFrist(x, y, naa));
  }
  return [...annonser].sort((x, y) => sammenlignFrist(x, y, naa));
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
// To lagre med samme grensesnitt (hentAlle, sett, fjern):
//   LokalLager    – localStorage, brukes når du ikke er innlogget (bare denne nettleseren)
//   SupabaseLager – tabellen job_status, brukes når du er innlogget (synkes PC og mobil)
// Begge gir { <job_id>: { status: "sokt" | "krysset_ut", job: {...}, updated_at } }.

const LokalLager = {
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

  tom() { this._skriv({}); },
};

// Innlogget bruker og Supabase-klienten (null når Supabase ikke er satt opp eller du er utlogget).
let sb = null;
let bruker = null;

const SupabaseLager = {
  async hentAlle() {
    const { data, error } = await sb.from("job_status").select("job_id, status, job, updated_at");
    if (error) throw error;
    return Object.fromEntries(data.map((r) => [r.job_id, { status: r.status, job: r.job, updated_at: r.updated_at }]));
  },

  async sett(id, status, job) {
    // upsert = sett inn, eller oppdater hvis raden (user_id, job_id) finnes fra før.
    const { error } = await sb.from("job_status").upsert(
      { user_id: bruker.id, job_id: id, status, job, updated_at: new Date().toISOString() },
      { onConflict: "user_id,job_id" });
    if (error) throw error;
  },

  async fjern(id) {
    // RLS sørger for at bare dine egne rader kan slettes.
    const { error } = await sb.from("job_status").delete().eq("job_id", id);
    if (error) throw error;
  },
};

/** Lageret som gjelder nå: Supabase når du er innlogget, ellers nettleseren. */
const Lager = {
  aktivt() { return bruker ? SupabaseLager : LokalLager; },
  hentAlle() { return this.aktivt().hentAlle(); },
  sett(id, status, job) { return this.aktivt().sett(id, status, job); },
  fjern(id) { return this.aktivt().fjern(id); },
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

/** Ett faktafelt: etikett (fet) over verdien. */
function fakt(navn, verdi) {
  const dd = el("dd", { text: verdi || IKKE_OPPGITT });
  if (!verdi) dd.classList.add("mangler");
  return el("div", { class: "fakt" }, el("dt", { text: navn }), dd);
}

/** «Sjekk krav»-merket med et eget tooltip som forklarer hvorfor.
 *  Et eget element (ikke bare title=) så forklaringen også vises ved trykk på mobil. */
let tooltipNr = 0;
function sjekkKravMerke(a) {
  const forklaring = (a.sjekk_krav_forklaring && a.sjekk_krav_forklaring.length)
    ? a.sjekk_krav_forklaring : ["Les kravene i annonsen nøye."];
  const id = `tips-${++tooltipNr}`;
  const tips = el("span", { class: "tooltip", role: "tooltip", id });
  if (forklaring.length === 1) tips.textContent = forklaring[0];
  else tips.append(el("ul", {}, ...forklaring.map((f) => el("li", { text: f }))));
  const knapp = el("button", { type: "button", class: "merke merke-sjekk", "aria-describedby": id,
                               "aria-expanded": "false", text: "Sjekk krav" });
  knapp.addEventListener("click", (hendelse) => {
    hendelse.stopPropagation();                  // ikke lukk med en gang (se lukkTooltips)
    const apen = !wrapper.classList.contains("apen");
    lukkTooltips();
    wrapper.classList.toggle("apen", apen);
    knapp.setAttribute("aria-expanded", String(apen));
  });
  const wrapper = el("span", { class: "tips-wrapper" }, knapp, tips);
  return wrapper;
}

function lukkTooltips() {
  for (const w of document.querySelectorAll(".tips-wrapper.apen")) {
    w.classList.remove("apen");
    w.querySelector("button").setAttribute("aria-expanded", "false");
  }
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
  if (a.manuell) merker.append(el("span", { class: "merke merke-manuell", text: "Lagt til selv" }));
  if (a.lopende_frist) merker.append(el("span", { class: "merke merke-snarest", text: "Søk snarest" }));
  if (a.sjekk_krav) merker.append(sjekkKravMerke(a));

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

  // Faktafeltene ligger i to små kolonner.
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
        el("p", { class: "selskap", text: a.selskap || IKKE_OPPGITT }),
        el("p", { class: "lagt-ut", text: lagtUtTekst(a, naa) || "" })),
      el("div", { class: "knapper" }, hake, kryss)),
    fakta,
    bunn);
}


// ================================================================ Tegning av siden

let tilstand = { by: "oslo", annonser: [], manuelle: [], meta: {}, statuser: {}, sistOppdatert: null,
                 forrige: null, sortering: "frist", varsel: null };

/** Er fristen passert? (Løpende frist eller ingen frist = ikke utløpt.) */
function erUtlopt(a, naa) {
  const f = a && !a.lopende_frist ? lesFrist(a.frist) : null;
  return !!f && f.ms < naa;
}

/** Annonsene for byen nå: fra jobs-fila pluss de du har lagt til selv (uten utløpte). */
function gjeldendeAnnonser(naa) {
  const egne = tilstand.manuelle.filter((a) => a.by === tilstand.by && !erUtlopt(a, naa));
  return [...tilstand.annonser, ...egne];
}

function tegn() {
  const naa = Date.now();
  const alle = gjeldendeAnnonser(naa);
  const iListen = new Map(alle.map((a) => [a.id, a]));
  const aktuelle = [], sokt = [], krysset = [];

  for (const a of alle) {
    if (!tilstand.statuser[a.id]) aktuelle.push(a);
  }
  // Søkt: nyeste data hvis annonsen fortsatt finnes, ellers øyeblikksbildet fra avhukingen.
  // Krysset ut: bare annonser som fortsatt finnes og ikke har utløpt.
  // Bare den valgte byen vises.
  for (const [id, rad] of Object.entries(tilstand.statuser)) {
    if ((rad.job?.by || "oslo") !== tilstand.by) continue;
    if (rad.status === "sokt") {
      const a = iListen.get(id) || rad.job;
      if (a) sokt.push(a);
    } else if (iListen.has(id) && !erUtlopt(iListen.get(id), naa)) {
      krysset.push(iListen.get(id));
    }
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
  try {
    // Byen lagres i øyeblikksbildet, så «Søkt» og «Krysset ut» kan vises per by.
    if (nyStatus) await Lager.sett(annonse.id, nyStatus, { ...annonse, by: tilstand.by });
    else await Lager.fjern(annonse.id);
    tilstand.statuser = await Lager.hentAlle();
  } catch (feil) {
    console.error(feil);
    visMelding("Kunne ikke lagre avhukingen. Sjekk nettforbindelsen og prøv igjen.");
  }
  tegn();
}

/** Sletter gamle «krysset ut»-rader for byen som vises (punkt 4). «Søkt»-rader slettes aldri.
 *
 *  En krysset_ut-rad slettes når
 *   - fristen har gått ut, eller
 *   - annonsen ikke finnes lenger OG siste kjøring var vellykket for alle kilder
 *     (meta.alle_kilder_ok), så en kilde som feiler én natt ikke sletter kryssene.
 *  Egne stillinger (m-…) slettes når de er borte fra lista over egne stillinger.
 */
async function ryddKryss() {
  const naa = Date.now();
  const iListen = new Map(gjeldendeAnnonser(naa).map((a) => [a.id, a]));
  const egneIder = new Set(tilstand.manuelle.map((a) => a.id));
  const slettes = [];
  for (const [id, rad] of Object.entries(tilstand.statuser)) {
    if (rad.status !== "krysset_ut" || (rad.job?.by || "oslo") !== tilstand.by) continue;
    const annonse = iListen.get(id) || rad.job;
    const borte = !iListen.has(id);
    const egen = id.startsWith("m-");
    if (erUtlopt(annonse, naa)
        || (borte && egen && tilstand.manuelleLastet && !egneIder.has(id))
        || (borte && !egen && tilstand.meta.alle_kilder_ok === true)) {
      slettes.push(id);
    }
  }
  if (!slettes.length) return;
  try {
    for (const id of slettes) await Lager.fjern(id);
    console.info(`Slettet ${slettes.length} gamle «krysset ut»-rader.`);
  } catch (feil) {
    console.error("Kunne ikke slette gamle kryss:", feil);
  }
  tilstand.statuser = await hentStatuser();
}


// ================================================================ Stillinger du legger til selv

/** Gjør en rad i manuelle_jobber om til en annonse med samme felt som i jobs-fila. */
function manuellTilAnnonse(r) {
  return {
    id: `m-${r.id}`, rad_id: r.id, manuell: true, by: r.by || "oslo",
    tittel: r.tittel, selskap: r.selskap, stillingstype: r.stillingstype, omrade: null,
    sted: r.sted, oppstart: r.oppstart, frist: r.lopende_frist ? null : r.frist,
    lopende_frist: !!r.lopende_frist, kilde: "Lagt til selv", url: r.url,
    forst_sett: r.opprettet, publisert: null, sjekk_krav: false, sjekk_krav_forklaring: [], relevans: 0,
  };
}

const ManuelleJobber = {
  /** Henter dine egne stillinger. Uten innlogging (eller før tabellen finnes): tom liste. */
  async hent() {
    if (!sb || !bruker) { tilstand.manuelleLastet = false; return []; }
    const { data, error } = await sb.from("manuelle_jobber").select("*").order("opprettet");
    if (error) {
      tilstand.manuelleLastet = false;
      if (!erManglendeTabell(error)) throw error;
      console.warn("Tabellen manuelle_jobber finnes ikke ennå (kjør supabase/manuelle_jobber.sql).");
      return [];
    }
    tilstand.manuelleLastet = true;
    return data.map(manuellTilAnnonse);
  },

  async leggTil(felt) {
    const { error } = await sb.from("manuelle_jobber").insert({ ...felt, user_id: bruker.id });
    if (error) throw error;
  },
};

function erManglendeTabell(feil) {
  return feil?.code === "42P01" || feil?.code === "PGRST205"
    || /does not exist|could not find the table/i.test(feil?.message || "");
}

async function lastManuelle() {
  try {
    tilstand.manuelle = await ManuelleJobber.hent();
  } catch (feil) {
    console.error(feil);
    tilstand.manuelle = [];
  }
  document.getElementById("legg-til-knapp").hidden = !bruker;
}

function koblLeggTil() {
  const dialog = document.getElementById("legg-til");
  const skjema = document.getElementById("legg-til-skjema");
  const feilfelt = document.getElementById("legg-til-feil");
  const lagre = document.getElementById("legg-til-lagre");
  const visFeil = (tekst) => { feilfelt.textContent = tekst; feilfelt.hidden = !tekst; };

  document.getElementById("legg-til-knapp").addEventListener("click", () => {
    skjema.reset();
    skjema.elements.sted.value = BYER[tilstand.by].navn;   // standard: byen som vises
    visFeil("");
    dialog.showModal();
    skjema.elements.tittel.focus();
  });
  document.getElementById("legg-til-avbryt").addEventListener("click", () => dialog.close());

  skjema.addEventListener("submit", async (hendelse) => {
    hendelse.preventDefault();
    const f = skjema.elements;
    const lopende = f.fristtype.value === "lopende";
    const url = f.url.value.trim();
    if (!f.tittel.value.trim()) return visFeil("Skriv inn en tittel.");
    if (!/^https?:\/\/\S+$/i.test(url)) return visFeil("Lenken må begynne med https:// eller http://.");
    if (!lopende && !f.frist.value) return visFeil("Velg en fristdato, eller kryss av for «Løpende».");
    lagre.disabled = true;
    try {
      await ManuelleJobber.leggTil({
        by: tilstand.by,
        tittel: f.tittel.value.trim(),
        selskap: f.selskap.value.trim() || null,
        url,
        stillingstype: f.stillingstype.value.trim() || null,
        frist: lopende ? null : f.frist.value,      // «2026-12-21» fra datofeltet
        lopende_frist: lopende,
        sted: f.sted.value.trim() || null,
        oppstart: f.oppstart.value.trim() || null,
      });
      dialog.close();
      await lastManuelle();
      tegn();
    } catch (feil) {
      console.error(feil);
      visFeil(erManglendeTabell(feil)
        ? "Tabellen manuelle_jobber finnes ikke ennå. Kjør supabase/manuelle_jobber.sql i Supabase."
        : "Kunne ikke lagre stillingen. Prøv igjen.");
    } finally {
      lagre.disabled = false;
    }
  });
}

/** Henter avhukingene fra det aktive lageret. Feiler Supabase, vises en melding. */
async function hentStatuser() {
  try {
    return await Lager.hentAlle();
  } catch (feil) {
    console.error(feil);
    visMelding("Kunne ikke hente avhukingene fra databasen. Prøv å laste siden på nytt.");
    return {};
  }
}


// ================================================================ Innlogging (Supabase)

const CFG = window.STILLINGSRADAR_CONFIG || {};

/** Sjekker at nøkkelen er den offentlige, ikke en hemmelig (service_role / sb_secret_). */
function erOffentligNokkel(nokkel) {
  if (nokkel.startsWith("sb_secret_")) return false;
  if (nokkel.startsWith("eyJ")) {
    try {
      const nyttelast = JSON.parse(atob(nokkel.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
      return nyttelast.role === "anon";
    } catch { return false; }
  }
  return nokkel.startsWith("sb_publishable_");
}

/** Leser feil fra en innloggingslenke som ikke virket (#error=…&error_description=…). */
function feilFraLenke() {
  const deler = new URLSearchParams(location.hash.slice(1));
  if (!deler.get("error")) return null;
  return deler.get("error_code") === "otp_expired"
    ? "Innloggingslenken er utløpt eller allerede brukt. Be om en ny nederst på siden."
    : "Innloggingen mislyktes. Be om en ny lenke nederst på siden.";
}

async function startSupabase() {
  const lenkefeil = feilFraLenke();
  if (!CFG.supabaseUrl || !CFG.supabaseAnonKey) return;        // ikke satt opp: bare localStorage
  if (!erOffentligNokkel(CFG.supabaseAnonKey)) {
    settVarsel("docs/config.js inneholder en hemmelig nøkkel. Bruk den offentlige (anon/publishable) nøkkelen.");
    return;
  }
  if (!window.supabase) {
    settVarsel("Kunne ikke laste innloggingen (Supabase). Avhukingene lagres bare i denne nettleseren.");
    return;
  }
  sb = window.supabase.createClient(CFG.supabaseUrl, CFG.supabaseAnonKey, {
    // implicit: lenken virker selv om den åpnes i en annen nettleser enn den som ba om den.
    auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true, flowType: "implicit" },
  });
  // getSession venter til en ev. innloggingslenke i adressen er lest.
  const { data } = await sb.auth.getSession();
  bruker = data.session?.user ?? null;
  if (bruker) await flyttLokaleAvhukinger();
  if (lenkefeil) settVarsel(lenkefeil);

  // Når du logger inn eller ut (også i en annen fane), hentes avhukingene på nytt.
  // setTimeout: Supabase anbefaler å ikke kalle databasen direkte inne i denne funksjonen.
  sb.auth.onAuthStateChange((_hendelse, session) => {
    const ny = session?.user ?? null;
    if ((ny?.id ?? null) === (bruker?.id ?? null)) return;
    setTimeout(async () => {
      bruker = ny;
      if (bruker) await flyttLokaleAvhukinger();
      tilstand.statuser = await hentStatuser();
      await lastManuelle();
      await ryddKryss();
      oppdaterInnlogging();
      tegn();
    }, 0);
  });
}

/** Avhukinger gjort i nettleseren før innlogging flyttes til databasen (databasen vinner ved konflikt). */
async function flyttLokaleAvhukinger() {
  const lokale = LokalLager._les();
  if (!Object.keys(lokale).length) return;
  try {
    const fjerne = await SupabaseLager.hentAlle();
    for (const [id, rad] of Object.entries(lokale)) {
      if (!fjerne[id]) await SupabaseLager.sett(id, rad.status, rad.job);
    }
    LokalLager.tom();
  } catch (feil) {
    console.error("Kunne ikke flytte lokale avhukinger:", feil);
  }
}

function oppdaterInnlogging() {
  const status = document.getElementById("innlogging-status");
  const skjema = document.getElementById("innlogging-skjema");
  const ut = document.getElementById("logg-ut");
  if (!sb) {
    status.textContent = "Avhukingene lagres bare i denne nettleseren.";
    skjema.hidden = true; ut.hidden = true;
  } else if (bruker) {
    status.textContent = `Innlogget som ${bruker.email}. Avhukingene synkes mellom PC og mobil.`;
    skjema.hidden = true; ut.hidden = false;
  } else {
    status.textContent = "Ikke innlogget. Avhukingene lagres bare i denne nettleseren.";
    skjema.hidden = false; ut.hidden = true;
  }
}

function koblInnlogging() {
  const skjema = document.getElementById("innlogging-skjema");
  const knapp = skjema.querySelector("button");
  skjema.addEventListener("submit", async (hendelse) => {
    hendelse.preventDefault();                  // ikke last siden på nytt
    const epost = document.getElementById("epost").value.trim();
    knapp.disabled = true;
    const status = document.getElementById("innlogging-status");
    try {
      const { error } = await sb.auth.signInWithOtp({
        email: epost,
        options: {
          // Lenken i e-posten sender deg tilbake til mappa siden ligger i, uten #by og filnavn:
          // http://localhost:8000/ lokalt, https://<bruker>.github.io/stillingsradar/ på GitHub Pages.
          emailRedirectTo: new URL(".", location.href).href,
          shouldCreateUser: false,              // bare brukere som er lagt inn i Supabase
        },
      });
      if (error) throw error;
      status.textContent = `Innloggingslenke sendt til ${epost}. Åpne e-posten og trykk på lenken.`;
    } catch (feil) {
      console.error(feil);
      const tekst = String(feil.message || feil).toLowerCase();
      status.textContent = tekst.includes("rate") || tekst.includes("security purposes")
        ? "For mange forsøk. Vent litt før du ber om en ny lenke."
        : tekst.includes("signup") || tekst.includes("not allowed")
          ? "Denne e-postadressen har ikke tilgang."
          : "Kunne ikke sende innloggingslenke. Prøv igjen.";
    } finally {
      knapp.disabled = false;
    }
  });
  document.getElementById("logg-ut").addEventListener("click", async () => {
    await sb.auth.signOut();                    // onAuthStateChange tar resten
  });
}

/** Varsel fra oppstarten (f.eks. utløpt innloggingslenke). Blir stående når du bytter by. */
function settVarsel(tekst) {
  tilstand.varsel = tekst;
  visMelding(tekst);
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
const BYER = {
  oslo: { navn: "Oslo", fil: "jobs_oslo.json",
          bilde: { src: "img/oslo.jpg", bredde: 2172, hoyde: 476 } },
  kobenhavn: {
    navn: "København", fil: "jobs_kobenhavn.json",
    bilde: { src: "img/kobenhavn.jpg", bredde: 2170, hoyde: 476 },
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
  await ryddKryss();
  tegn();
}

async function lastAnnonser(by) {
  const oppsett = BYER[by];
  tilstand.annonser = [];
  tilstand.meta = {};                         // ukjent kildestatus -> ingenting slettes
  tilstand.sistOppdatert = null;
  // Et varsel fra oppstarten går foran meldingen om at byen er under arbeid.
  if (tilstand.varsel) visMelding(tilstand.varsel);
  else visMelding(oppsett.underArbeid || "", "info");
  try {
    // no-cache: spør alltid serveren om fila er endret, så vi ikke viser gamle annonser.
    const svar = await fetch(oppsett.fil, { cache: "no-cache" });
    if (!svar.ok) throw new Error(`HTTP ${svar.status}`);
    const data = await svar.json();
    if (tilstand.by !== by) return;          // brukeren har byttet by mens vi ventet
    tilstand.annonser = data.annonser || [];
    tilstand.meta = data.meta || {};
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

  // Supabase først: en innloggingslenke legger nøkler i adressen (#access_token=…),
  // som må leses før byen settes i adressen.
  await startSupabase();
  koblInnlogging();
  koblLeggTil();
  oppdaterInnlogging();

  // Tooltips («Sjekk krav») lukkes ved klikk utenfor og med Escape.
  document.addEventListener("click", lukkTooltips);
  document.addEventListener("keydown", (h) => { if (h.key === "Escape") lukkTooltips(); });

  tilstand.statuser = await hentStatuser();
  await lastManuelle();
  await velgBy(startBy());
  forhandslastBilder();
  // Tegn på nytt hvert 5. minutt, så nedtellingen og «innen 7 dager» holder seg riktige.
  setInterval(tegn, 5 * 60 * 1000);
}

start();
