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


// ================================================================ Filter på stillingstype
// Kategorien settes av skriptet (scraper/kategori.py). Stillinger lagt til selv mangler den,
// så samme regler står her. Endres noe her, må det endres der også.

const FILTER_NOKKEL = "stillingsradar.filter.v1";
const FILTRE = {
  alle: "Ingen aktuelle annonser akkurat nå.",
  deltid: "Ingen aktuelle deltidsstillinger akkurat nå.",
  internship: "Ingen aktuelle internships akkurat nå.",
};
const ER_INTERNSHIP = /internship|praktikant|praktikplads|praksisplass|sommerintern|vinterintern|sommerpraktik|sommerstudent|sommerjobb?|sommervikar|sommertrainee|sommerprogram|winternship|\b(summer|winter) (analyst|associate|intern|job|trainee|program)/;
const ER_INTERN_TYPE = /\binterns?\b|\bpraktik\b|\bpraksis\b/;
const ER_DELTID = /vikar|deltid|engasjement|midlertidig|studiejob|student|part-time/;
// «Intern Revision» betyr «internal», og «AI i praksis» er ikke en praksisplass.
const ER_INTERN = /\binterns?\b(?! (revis|kontrol|service|kommunik|it\b|audit|drift|controller))|\bpraktik\b|(?<!\bi )\bpraksis\b/;
const ER_DELTID_TITTEL = /vikar|deltid|engasjement|midlertidig/;

function kategoriAv(a) {
  if (a.kategori === "deltid" || a.kategori === "internship") return a.kategori;
  const tittel = (a.tittel || "").toLowerCase(), type = (a.stillingstype || "").toLowerCase();
  if (ER_INTERNSHIP.test(`${tittel} ${type}`) || ER_INTERN_TYPE.test(type)) return "internship";
  if (ER_DELTID.test(type)) return "deltid";
  return ER_INTERN.test(tittel) && !ER_DELTID_TITTEL.test(tittel) ? "internship" : "deltid";
}

// Valget huskes per enhet og gjelder begge byene.
function lesFilter() {
  try {
    const valg = localStorage.getItem(FILTER_NOKKEL);
    return Object.hasOwn(FILTRE, valg) ? valg : "alle";
  } catch { return "alle"; }
}

function velgFilter(filter) {
  tilstand.filter = filter;
  for (const k of document.querySelectorAll(".filter-knapp")) {
    k.setAttribute("aria-pressed", String(k.dataset.filter === filter));
  }
}

function koblFilter() {
  velgFilter(lesFilter());
  for (const k of document.querySelectorAll(".filter-knapp")) {
    k.addEventListener("click", () => {
      velgFilter(k.dataset.filter);
      try { localStorage.setItem(FILTER_NOKKEL, k.dataset.filter); } catch { /* ignoreres */ }
      tegn();
    });
  }
}


// ================================================================ Lagring av ✓ og ✗
// Lagres i Supabase-tabellen job_status, så de synkes mellom PC og mobil.
// hentAlle() gir { <job_id>: { status: "sokt" | "krysset_ut", job: {...}, updated_at } }.

// Avhukinger fra før innlogging ble påkrevd kan ligge i nettleseren.
// De flyttes til databasen ved innlogging (flyttLokaleAvhukinger).
const GamleAvhukinger = {
  NOKKEL: "stillingsradar.status.v1",
  les() {
    try { return JSON.parse(localStorage.getItem(this.NOKKEL)) || {}; }
    catch { return {}; }
  },
  slett() {
    try { localStorage.removeItem(this.NOKKEL); } catch { /* ignoreres */ }
  },
};

// Supabase-klienten (null hvis den ikke kunne startes) og innlogget bruker (null når du er utlogget).
let sb = null;
let bruker = null;

const Lager = {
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
  // Stillinger fra e-postvarslene der fristen ikke ble funnet hos NAV, Jobindex eller arbeidsgiveren.
  if (a.sjekk_frist) {
    merker.append(el("span", { class: "merke merke-sjekk",
                               title: "Fristen er ikke funnet. Se annonsen.", text: "Sjekk frist" }));
  }

  const hake = el("button", {
    class: "firkant hake glass glass-lys", type: "button",
    "aria-pressed": String(status === "sokt"),
    "aria-label": status === "sokt" ? "Angre «søkt»" : "Merk som søkt",
    title: status === "sokt" ? "Angre «søkt»" : "Merk som søkt",
  }, ikon("hake"));
  const kryss = el("button", {
    class: "firkant kryss glass glass-lys", type: "button",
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
  // E-postvarslene: lenken til arbeidsgiverens egen annonse i tillegg til LinkedIn/FINN.
  if (/^https?:\/\//i.test(a.detaljer_url || "") && a.detaljer_url !== a.url) {
    bunn.append(el("a", { class: "se-annonse knapp glass glass-lys", href: a.detaljer_url, target: "_blank",
                          rel: "noopener noreferrer",
                          text: a.detaljer_kilde === "Arbeidsgiverens nettside"
                            ? "Se annonse hos arbeidsgiver" : `Se annonse hos ${a.detaljer_kilde || "arbeidsgiver"}` }));
  }
  if (/^https?:\/\//i.test(a.url || "")) {
    bunn.append(el("a", { class: "se-annonse knapp glass glass-lys glass-hoved", href: a.url, target: "_blank",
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
                 forrige: null, sortering: "frist", filter: "alle" };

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
  // Filteret gjelder bare «Aktuelle».
  const filter = tilstand.filter;
  const viste = aktuelle.filter((a) => filter === "alle" || kategoriAv(a) === filter);
  fyll("aktuelle", sorter(viste, naa, maate), null, valg, FILTRE[filter]);
  fyll("sokt", sorter(sokt, naa, maate), "sokt", valg, "Du har ikke huket av noen annonser som søkt ennå.");
  fyll("krysset", sorter(krysset, naa, maate), "krysset_ut", valg, "Ingen annonser er krysset ut.");
}

function fyll(navn, annonser, status, valg, tomTekst) {
  const liste = document.getElementById(`liste-${navn}`);
  liste.replaceChildren(...(annonser.length
    ? annonser.map((a) => lagKort(a, status, valg))
    : [el("p", { class: "tom", text: tomTekst })]));
  // «Aktuelle» har ingen overskrift, og dermed ingen teller.
  const teller = document.getElementById(`teller-${navn}`);
  if (teller) teller.textContent = `(${annonser.length})`;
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
    tittel: r.tittel, selskap: r.selskap, stillingstype: r.stillingstype, omrade: r.omrade ?? null,
    kategori: r.kategori ?? null, kort_beskrivelse: r.kort_beskrivelse ?? null,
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
    const rad = { ...felt, user_id: bruker.id };
    let { error } = await sb.from("manuelle_jobber").insert(rad);
    if (error?.code === "PGRST204") {
      // De nye kolonnene finnes ikke ennå. Lagre resten heller enn å miste alt.
      console.warn("Kjør supabase/manuelle_jobber_nye_felt.sql for å lagre område, kategori og beskrivelse.");
      const { omrade, kategori, kort_beskrivelse, ...gamle } = rad;
      ({ error } = await sb.from("manuelle_jobber").insert(gamle));
    }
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
}

/** Ber Edge Function-en «hent-annonse» lese annonsen. Returnerer { felt, beskjed }; felt er null når det ikke gikk. */
async function hentAnnonse(url) {
  const { data, error } = await sb.functions.invoke("hent-annonse", { body: { url } });
  if (error) {
    console.error("hent-annonse:", error);
    return { felt: null, beskjed: "Kunne ikke hente annonsen akkurat nå. Fyll ut feltene selv." };
  }
  if (!data?.hentet) return { felt: null, beskjed: data?.beskjed || "Siden kunne ikke hentes. Fyll ut feltene selv." };
  return { felt: data.felt, beskjed: "" };
}

const MANGLER = { tittel: "tittel", selskap: "selskap", sted: "sted", oppstart: "oppstart", stillingstype: "stillingstype",
  omrade: "område", kort_beskrivelse: "kort beskrivelse" };

/** Skjemaet «Legg til stilling» i to steg: lenke -> ferdig utfylte felt som du kan rette før du lagrer. */
function koblLeggTil() {
  const dialog = document.getElementById("legg-til");
  const hentSkjema = document.getElementById("hent-skjema"), skjema = document.getElementById("legg-til-skjema");
  const hentKnapp = document.getElementById("hent-knapp"), lagre = document.getElementById("legg-til-lagre");
  const info = document.getElementById("legg-til-info");
  const vis = (id, tekst) => { const p = document.getElementById(id); p.textContent = tekst; p.hidden = !tekst; };
  const visFeil = (tekst) => vis("legg-til-feil", tekst);
  const visSteg = (steg2) => { hentSkjema.hidden = steg2; skjema.hidden = !steg2; };
  let runde = 0;          // øker når skjemaet åpnes eller lukkes, så et sent svar ikke fyller ut feil skjema

  const gyldigLenke = (url) => /^https?:\/\/\S+$/i.test(url);

  document.getElementById("legg-til-knapp").addEventListener("click", () => {
    runde++;
    hentSkjema.reset();
    vis("hent-feil", "");
    hentKnapp.disabled = false;
    hentKnapp.textContent = "Hent";
    visSteg(false);
    dialog.showModal();
    hentSkjema.elements.url.focus();
  });
  dialog.addEventListener("close", () => { runde++; });
  for (const knapp of dialog.querySelectorAll("[data-lukk]")) knapp.addEventListener("click", () => dialog.close());

  hentSkjema.addEventListener("submit", async (hendelse) => {
    hendelse.preventDefault();
    const url = hentSkjema.elements.url.value.trim();
    if (!gyldigLenke(url)) return vis("hent-feil", "Lenken må begynne med https:// eller http://.");
    vis("hent-feil", "");
    const minRunde = runde;
    hentKnapp.disabled = true;
    hentKnapp.textContent = "Henter …";
    let svar;
    try {
      svar = await hentAnnonse(url);
    } catch (feil) {
      console.error(feil);
      svar = { felt: null, beskjed: "Kunne ikke hente annonsen akkurat nå. Fyll ut feltene selv." };
    }
    if (minRunde !== runde) return;                     // lukket mens vi ventet
    fyllSkjema(url, svar);
    visSteg(true);
    (skjema.elements.tittel.value ? lagre : skjema.elements.tittel).focus();
  });

  function fyllSkjema(url, { felt, beskjed }) {
    const f = skjema.elements;
    skjema.reset();
    visFeil("");
    f.url.value = url;
    for (const navn of [...Object.keys(MANGLER), "kategori"]) f[navn].value = felt?.[navn] ?? "";
    f.frist.value = felt?.frist ?? "";
    f.fristtype.value = felt?.lopende_frist ? "lopende" : "dato";
    const mangler = Object.entries(MANGLER).filter(([navn]) => !f[navn].value).map(([, tekst]) => tekst);
    if (!felt?.lopende_frist && !f.frist.value) mangler.unshift("søknadsfrist");
    info.textContent = beskjed || (mangler.length
      ? `Fant ikke ${mangler.length > 1 ? mangler.slice(0, -1).join(", ") + " og " : ""}${mangler.at(-1)}. Se over feltene før du lagrer.`
      : "Se over feltene før du lagrer.");
  }

  skjema.addEventListener("submit", async (hendelse) => {
    hendelse.preventDefault();
    const f = skjema.elements;
    const tekst = (navn) => f[navn].value.trim() || null;
    const lopende = f.fristtype.value === "lopende";
    if (!tekst("tittel")) return visFeil("Skriv inn en tittel.");
    if (!gyldigLenke(f.url.value.trim())) return visFeil("Lenken må begynne med https:// eller http://.");
    if (!lopende && !f.frist.value) return visFeil("Velg en fristdato, eller kryss av for «Løpende».");
    lagre.disabled = true;
    try {
      await ManuelleJobber.leggTil({
        by: tilstand.by,
        tittel: tekst("tittel"),
        selskap: tekst("selskap"),
        url: tekst("url"),
        stillingstype: tekst("stillingstype"),
        frist: lopende ? null : f.frist.value,      // «2026-12-21» fra datofeltet
        lopende_frist: lopende,
        sted: tekst("sted"),
        oppstart: tekst("oppstart"),
        omrade: tekst("omrade"),
        kategori: tekst("kategori"),
        kort_beskrivelse: tekst("kort_beskrivelse"),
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

/** Henter avhukingene. Feiler Supabase, vises en melding. */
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

/** Leser det Supabase legger i adressen når du kommer fra en lenke i en e-post. */
function lesLenke() {
  const deler = new URLSearchParams(location.hash.slice(1));
  if (deler.get("error")) {
    history.replaceState(null, "", location.pathname);   // så feilen ikke vises igjen ved ny lasting
    return { feil: deler.get("error_code") === "otp_expired"
      ? "Lenken er utløpt eller allerede brukt. Be om en ny med «Glemt passord / sett passord»."
      : "Lenken virket ikke. Be om en ny med «Glemt passord / sett passord»." };
  }
  // recovery = «glemt passord» (hendelsen PASSWORD_RECOVERY), invite = invitasjon.
  // Vi leser adressen og ikke hendelsen, for hendelsen sendes også til andre åpne faner.
  return { settPassord: deler.has("access_token") && ["recovery", "invite"].includes(deler.get("type")) };
}

/** Starter Supabase og leser en lagret økt. Returnerer en feilmelding, eller null når alt er i orden. */
async function startSupabase() {
  if (!CFG.supabaseUrl || !CFG.supabaseAnonKey) return "Supabase er ikke satt opp i docs/config.js.";
  if (!erOffentligNokkel(CFG.supabaseAnonKey)) {
    return "docs/config.js inneholder en hemmelig nøkkel. Bruk den offentlige (anon/publishable) nøkkelen.";
  }
  if (!window.supabase) return "Kunne ikke laste innloggingen. Sjekk nettforbindelsen og last siden på nytt.";
  sb = window.supabase.createClient(CFG.supabaseUrl, CFG.supabaseAnonKey, {
    // persistSession: økten huskes i nettleseren, så du slipper å logge inn hver gang.
    // implicit: lenken i e-posten virker også i en annen nettleser enn den som ba om den.
    auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true, flowType: "implicit" },
  });
  // getSession venter til en ev. lenke i adressen er lest.
  const { data } = await sb.auth.getSession();
  bruker = data.session?.user ?? null;

  // Når du logger inn eller ut (også i en annen fane), byttes det mellom innlogging og siden.
  // setTimeout: Supabase anbefaler å ikke kalle databasen direkte inne i denne funksjonen.
  sb.auth.onAuthStateChange((_hendelse, session) => {
    const ny = session?.user ?? null;
    if ((ny?.id ?? null) === (bruker?.id ?? null)) return;
    bruker = ny;
    setTimeout(() => (bruker ? visSiden() : visInnlogging()), 0);
  });
  return null;
}

/** Avhukinger gjort i nettleseren før innlogging flyttes til databasen (databasen vinner ved konflikt). */
async function flyttLokaleAvhukinger() {
  const lokale = GamleAvhukinger.les();
  if (!Object.keys(lokale).length) return;
  try {
    const fjerne = await Lager.hentAlle();
    for (const [id, rad] of Object.entries(lokale)) {
      if (!fjerne[id]) await Lager.sett(id, rad.status, rad.job);
    }
    GamleAvhukinger.slett();
  } catch (feil) {
    console.error("Kunne ikke flytte lokale avhukinger:", feil);
  }
}

const INNLOGGINGSSKJEMAER = ["logg-inn-skjema", "glemt-skjema", "nytt-passord-skjema"];

/** Viser innloggingsskjermen med ett av skjemaene, og skjuler selve siden. */
function visInnlogging(skjemaId = "logg-inn-skjema", { info = "", feil = "" } = {}) {
  for (const d of document.querySelectorAll("dialog[open]")) d.close();
  document.getElementById("side").hidden = true;
  settKontomeny(false);
  document.getElementById("innlogging").hidden = false;
  for (const id of INNLOGGINGSSKJEMAER) {
    const skjema = document.getElementById(id);
    skjema.hidden = id !== skjemaId;
    tomPassord(skjema);
    visSkjemafeil(skjema, id === skjemaId ? feil : "");
  }
  const infofelt = document.getElementById("innlogging-info");
  infofelt.textContent = info;
  infofelt.hidden = !info;
  if (!bruker) {                               // ikke la dine data ligge igjen etter utlogging
    tilstand.statuser = {};
    tilstand.manuelle = [];
    tegn();
  }
  const skjema = document.getElementById(skjemaId);
  if (bruker) skjema.elements.epost.value = bruker.email;
  [...skjema.elements].find((f) => f.tagName === "INPUT" && !f.hidden && !f.value)?.focus();
}

/** Viser selve siden og henter annonser, avhukinger og egne stillinger. */
async function visSiden() {
  document.getElementById("innlogging").hidden = true;
  document.getElementById("side").hidden = false;
  document.getElementById("konto-epost").textContent = bruker.email;
  await flyttLokaleAvhukinger();
  tilstand.statuser = await hentStatuser();
  await lastManuelle();
  if (!bruker) return;                         // logget ut mens vi ventet
  await velgBy(startBy());
  forhandslastBilder();
}

function visSkjemafeil(skjema, tekst) {
  const felt = skjema.querySelector(".skjema-feil");
  felt.textContent = tekst;
  felt.hidden = !tekst;
}

function tomPassord(skjema) {
  for (const felt of skjema.querySelectorAll('input[type="password"]')) felt.value = "";
}

/** Norsk forklaring på en feil fra Supabase sin innlogging. */
function innloggingsfeil(feil) {
  switch (feil?.code) {
    case "invalid_credentials": return "Feil e-post eller passord. Prøv igjen.";
    case "email_not_confirmed": return "E-postadressen er ikke bekreftet. Bruk «Glemt passord / sett passord».";
    case "over_request_rate_limit":
    case "over_email_send_rate_limit": return "For mange forsøk. Vent litt før du prøver igjen.";
    case "same_password": return "Det nye passordet må være et annet enn det du har nå.";
    case "weak_password": return "Passordet er for svakt. Velg et lengre passord med flere typer tegn.";
    case "reauthentication_needed":
    case "session_not_found": return "Det er for lenge siden du logget inn. Logg ut, og bruk «Glemt passord / sett passord».";
    case "email_provider_disabled": return "Innlogging med e-post og passord er slått av i Supabase.";
  }
  if (feil?.status === 429) return "For mange forsøk. Vent litt før du prøver igjen.";
  if (feil?.name === "AuthRetryableFetchError") return "Fikk ikke kontakt med innloggingen. Sjekk nettforbindelsen.";
  return "Noe gikk galt. Prøv igjen.";
}

/** Sjekker det nye passordet. Returnerer en feilmelding, eller "" når det er i orden. */
function sjekkNyttPassord(passord, gjenta) {
  if (passord.length < 8) return "Passordet må ha minst 8 tegn.";
  if (passord !== gjenta) return "Passordene er ikke like.";
  return "";
}

/** Felles for skjemaene: stopper vanlig innsending, sperrer knappen og viser feil.
 *  sjekk(felter) gir en feilmelding eller "". send(felter) snakker med Supabase og kaster ved feil. */
function koblSkjema(id, sjekk, send) {
  const skjema = document.getElementById(id);
  const knapp = skjema.querySelector('button[type="submit"]');
  skjema.addEventListener("submit", async (hendelse) => {
    hendelse.preventDefault();                  // ikke last siden på nytt
    const mangel = sjekk(skjema.elements);
    visSkjemafeil(skjema, mangel);
    if (mangel) return;
    knapp.disabled = true;
    try {
      await send(skjema.elements);
      tomPassord(skjema);
    } catch (feil) {
      console.error(feil);
      visSkjemafeil(skjema, innloggingsfeil(feil));
    } finally {
      knapp.disabled = false;
    }
  });
}

async function lagreNyttPassord(felter) {
  const { error } = await sb.auth.updateUser({ password: felter.passord.value });
  if (error) throw error;
}

/** Åpner eller lukker brukermenyen øverst til høyre. */
function settKontomeny(apen) {
  document.getElementById("konto-meny").hidden = !apen;
  document.getElementById("konto-knapp").setAttribute("aria-expanded", String(apen));
}

function koblKontomeny() {
  const konto = document.getElementById("konto");
  const knapp = document.getElementById("konto-knapp");
  const meny = document.getElementById("konto-meny");
  knapp.addEventListener("click", () => settKontomeny(meny.hidden));
  meny.addEventListener("click", (h) => { if (h.target.closest("button")) settKontomeny(false); });
  // Lukkes ved klikk utenfor, når Tab flytter fokus ut av menyen, og med Escape.
  document.addEventListener("click", (h) => { if (!konto.contains(h.target)) settKontomeny(false); });
  konto.addEventListener("focusout", (h) => {
    if (h.relatedTarget && !konto.contains(h.relatedTarget)) settKontomeny(false);
  });
  document.addEventListener("keydown", (h) => {
    if (h.key !== "Escape" || meny.hidden) return;
    settKontomeny(false);
    knapp.focus();
  });
}

function koblInnlogging() {
  const epostMangler = (f) => (/^\S+@\S+$/.test(f.epost.value.trim()) ? "" : "Skriv inn e-postadressen din.");

  koblSkjema("logg-inn-skjema",
    (f) => epostMangler(f) || (f.passord.value ? "" : "Skriv inn passordet."),
    async (f) => {
      const { error } = await sb.auth.signInWithPassword({ email: f.epost.value.trim(), password: f.passord.value });
      if (error) throw error;                   // onAuthStateChange viser siden
    });

  koblSkjema("glemt-skjema", epostMangler, async (f) => {
    const epost = f.epost.value.trim();
    const { error } = await sb.auth.resetPasswordForEmail(epost, {
      // Tilbake til mappa siden ligger i, uten #by og filnavn:
      // http://localhost:8000/ lokalt, https://<bruker>.github.io/stillingsradar/ på GitHub Pages.
      redirectTo: new URL(".", location.href).href,
    });
    if (error) throw error;
    visInnlogging("logg-inn-skjema", {
      info: `Har ${epost} tilgang, kommer det straks en e-post. Trykk på lenken i den for å velge passord.` });
  });

  const sjekkPassord = (f) => sjekkNyttPassord(f.passord.value, f.gjenta.value);
  koblSkjema("nytt-passord-skjema", sjekkPassord, async (f) => {
    await lagreNyttPassord(f);
    await visSiden();
    visMelding("Passordet er lagret.", "info");
  });

  const dialog = document.getElementById("bytt-passord");
  const byttSkjema = document.getElementById("bytt-passord-skjema");
  koblSkjema("bytt-passord-skjema", sjekkPassord, async (f) => {
    await lagreNyttPassord(f);
    dialog.close();
    visMelding("Passordet er byttet.", "info");
  });
  dialog.addEventListener("close", () => tomPassord(byttSkjema));
  document.getElementById("bytt-passord-avbryt").addEventListener("click", () => dialog.close());
  document.getElementById("bytt-passord-knapp").addEventListener("click", () => {
    visSkjemafeil(byttSkjema, "");
    byttSkjema.elements.epost.value = bruker.email;
    dialog.showModal();
    byttSkjema.elements.passord.focus();
  });

  document.getElementById("til-glemt").addEventListener("click", () => {
    const epost = document.getElementById("logg-inn-skjema").elements.epost.value;
    document.getElementById("glemt-skjema").elements.epost.value = epost;
    visInnlogging("glemt-skjema");
  });
  document.getElementById("til-logg-inn").addEventListener("click", () => visInnlogging());

  document.getElementById("logg-ut").addEventListener("click", async () => {
    // local: bare denne nettleseren. Mobilen forblir innlogget når du logger ut på PC-en.
    const { error } = await sb.auth.signOut({ scope: "local" });   // onAuthStateChange tar resten
    if (error) visMelding("Kunne ikke logge ut. Sjekk nettforbindelsen og prøv igjen.");
  });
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
  visMelding("", "info");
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
    visMelding("Kunne ikke laste annonsene. Prøv å laste siden på nytt.");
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

  koblFilter();

  // Byknappene og adressen (#oslo / #kobenhavn).
  for (const knapp of document.querySelectorAll(".by-knapp")) {
    knapp.addEventListener("click", () => { if (knapp.dataset.by !== tilstand.by) velgBy(knapp.dataset.by); });
  }
  window.addEventListener("hashchange", () => {
    const by = byFraAdresse();
    if (bruker && by && by !== tilstand.by) velgBy(by);
  });

  koblInnlogging();
  koblKontomeny();
  koblLeggTil();

  // Tooltips («Sjekk krav») lukkes ved klikk utenfor og med Escape.
  document.addEventListener("click", lukkTooltips);
  document.addEventListener("keydown", (h) => { if (h.key === "Escape") lukkTooltips(); });

  // Adressen må leses først: Supabase fjerner nøklene fra en e-postlenke (#access_token=…).
  const lenke = lesLenke();
  const oppstartsfeil = await startSupabase();
  if (oppstartsfeil) {
    visInnlogging("logg-inn-skjema", { feil: oppstartsfeil });
    for (const k of document.querySelectorAll("#logg-inn-skjema button")) k.disabled = true;
    return;
  }
  if (bruker && lenke.settPassord) visInnlogging("nytt-passord-skjema");
  else if (bruker) await visSiden();
  else visInnlogging("logg-inn-skjema", { feil: lenke.feil });

  // Tegn på nytt hvert 5. minutt, så nedtellingen og «innen 7 dager» holder seg riktige.
  setInterval(() => { if (bruker) tegn(); }, 5 * 60 * 1000);
}

start();
