// Leser en stillingsannonse ut av HTML-en til en nettside. Ingen nettkall her, så den kan testes alene.
//
// Rekkefølge for hvert felt:
//   1. strukturerte data (JSON-LD «JobPosting») som mange stillingssider legger i koden til Google
//   2. tittel og selskap fra det nettstedet selv viser (og:title, faste felt som «Arbeidsgiver» og «Sted»)
//   3. annonseteksten (frist og oppstart)
// Finner vi ikke et felt, blir det null. Vi gjetter ikke.

import R from "./regler.js";

const M = Object.fromEntries(Object.entries(R.monstre).map(([navn, { m, f }]) => [navn, new RegExp(m, f)]));
const alle = (navn) => new RegExp(M[navn].source, M[navn].flags + "g");


// ---------------------------------------------------------------- Hvilke sider kan hentes?

// Nettsteder som ikke skal hentes automatisk.
const IKKE_HENT = [
  { domene: "linkedin.com", navn: "LinkedIn" },
  { domene: "lnkd.in", navn: "LinkedIn" },
  // FINNs vilkår forbyr automatiserte tjenester uten skriftlig samtykke (se SPEC.md).
  { domene: "finn.no", navn: "FINN" },
];

/** Sjekker lenken. Gir { url }, eller { feil } med en forklaring som kan vises på siden. */
export function sjekkLenke(tekst) {
  let url;
  try { url = new URL(String(tekst).trim()); } catch { return { feil: "Lenken er ikke gyldig." }; }
  if (!["https:", "http:"].includes(url.protocol)) return { feil: "Lenken må begynne med https:// eller http://." };
  const vert = url.hostname.toLowerCase().replace(/\.$/, "");
  const sperret = IKKE_HENT.find(({ domene }) => vert === domene || vert.endsWith("." + domene));
  if (sperret) return { feil: `Annonser fra ${sperret.navn} hentes ikke automatisk. Fyll ut feltene selv.` };
  // Bare vanlige nettsteder: ikke IP-adresser, interne navn, egne porter eller innlogging i lenken.
  const internt = !vert.includes(".") || /^[\d.]+$/.test(vert) || vert.startsWith("[")
    || /\.(localhost|local|internal|lan|home|arpa)$/.test(vert);
  if (internt || url.port || url.username || url.password) return { feil: "Denne adressen kan ikke hentes." };
  // Jobindex: bruk annonsesiden. robots.txt tillater ikke videresendingslenkene (/c?t=h1726253).
  const id = /(^|\.)jobindex\.dk$/.test(vert) && /[?&/=]([hr]\d{5,})\b/.exec(url.pathname + url.search);
  if (id) url = new URL(`https://www.jobindex.dk/vis-job/${id[1]}`);
  url.hash = "";
  return { url };
}


// ---------------------------------------------------------------- HTML -> tekst

const ENTITETER = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ", aelig: "æ", oslash: "ø", aring: "å",
  AElig: "Æ", Oslash: "Ø", Aring: "Å", eacute: "é", ouml: "ö", auml: "ä", uuml: "ü", ndash: "–", mdash: "—",
  hellip: "…", bull: "•", middot: "·", laquo: "«", raquo: "»", rsquo: "’", lsquo: "‘", rdquo: "”", ldquo: "“", shy: "" };

function avkod(tekst) {
  return tekst.replace(/&(?:#(\d+)|#x([\da-f]+)|(\w+));/gi, (hele, des, hex, navn) => {
    if (navn) return ENTITETER[navn] ?? hele;
    const kode = des ? Number(des) : parseInt(hex, 16);
    return kode > 0 && kode <= 0x10ffff ? String.fromCodePoint(kode) : "";
  });
}

/** Teksten i HTML-en, én linje per avsnitt, overskrift eller punkt. */
export function tilLinjer(html) {
  const t = html
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/<(script|style|noscript|template|nav|footer|aside|button|select)\b[\s\S]*?<\/\1\s*>/gi, "\n")
    // Ikoner: behold navnet («Arbeidsgiver»), for det er ofte ledeteksten til feltet ved siden av.
    .replace(/<svg\b[^>]*>([\s\S]*?)<\/svg\s*>/gi, (_, inni) => "\n" + (/<title[^>]*>([^<]*)/i.exec(inni)?.[1] ?? "") + "\n")
    .replace(/\s+/g, " ")
    .replace(/<\/?(p|div|li|ul|ol|br|h[1-6]|dt|dd|dl|tr|td|th|table|section|article|header|main|label|hr|blockquote)\b[^>]*>/gi, "\n")
    .replace(/<[^>]+>/g, "");
  return avkod(t).split("\n").map((l) => l.replace(/\s+/g, " ").trim()).filter(Boolean);
}

const ren = (v) => (typeof v === "string" ? tilLinjer(v).join(" ") || null : null);

/** Delen av siden der selve annonsen står, uten menyer og «lignende annonser». */
function annonsedel(html, jobindex) {
  if (jobindex) {
    const start = html.search(/<div[^>]*class="jobad-element-area"/);
    if (start >= 0) {
      const rest = html.slice(start);
      const slutt = rest.search(/<[^>]*class="[^"]*(jix_appetizer_toolbar|jix-toolbar__companyprofile|jobtext-map)/);
      return slutt > 0 ? rest.slice(0, slutt) : rest;
    }
  }
  return /<main\b[\s\S]*<\/main\s*>/i.exec(html)?.[0] ?? /<body\b[\s\S]*/i.exec(html)?.[0] ?? html;
}

/** arbeidsplassen.no: bare selve annonseteksten, uten faktaboksen over og «Om bedriften» under. */
function navTekst(html) {
  const start = html.search(/<div[^>]*class="[^"]*job-posting-text/);
  if (start < 0) return [];
  const rest = html.slice(start), slutt = rest.search(/Kontaktperson(er)? for stillingen|id="employer-details-heading"/);
  return tilLinjer(slutt > 0 ? rest.slice(0, rest.lastIndexOf("<", slutt)) : rest);
}

const LIGNENDE = /^(lignende|relaterte|flere|andre) (annonser|stillinger|jobber|ledige)|^(lignende|similar|related) jobs?|^se også/i;


// ---------------------------------------------------------------- Strukturerte data

function finnJobPosting(html) {
  for (const [, json] of html.matchAll(/<script\b[^>]*application\/ld\+json[^>]*>([\s\S]*?)<\/script\s*>/gi)) {
    let data;
    try { data = JSON.parse(json.trim()); } catch { continue; }      // ødelagt JSON: prøv neste
    const ko = [data];
    while (ko.length) {
      const d = ko.shift();
      if (Array.isArray(d)) ko.push(...d);
      else if (d && typeof d === "object") {
        if ([d["@type"]].flat().includes("JobPosting")) return d;
        if (d["@graph"]) ko.push(d["@graph"]);
      }
    }
  }
  return null;
}

function metafelt(html) {
  const ut = {};
  for (const [tagg] of html.matchAll(/<meta\b[^>]*>/gi)) {
    const navn = /\b(?:property|name)\s*=\s*["']([^"']+)["']/i.exec(tagg)?.[1].toLowerCase();
    const verdi = /\bcontent\s*=\s*(?:"([^"]*)"|'([^']*)')/i.exec(tagg);
    if (navn && verdi) ut[navn] ??= avkod(verdi[1] ?? verdi[2]).trim();
  }
  return ut;
}


// ---------------------------------------------------------------- Tittel, selskap og sted

/** Fjerner nettstedets navn og annonsenummer bakerst: «Student - 1726253 | Jobindex» -> «Student». */
function rensTittel(tittel, vert, nettsted) {
  if (!tittel) return null;
  const merke = vert.replace(/^www\./, "").split(".")[0];
  const deler = tittel.replace(/\s+/g, " ").trim().split(/(\s[|–—-]\s)/);
  while (deler.length > 2) {
    const siste = deler.at(-1).toLowerCase();
    const erNettsted = siste === nettsted?.toLowerCase() || siste.replace(/[^\p{L}\p{N}]/gu, "").startsWith(merke);
    if (!erNettsted && !/^\d{5,}$/.test(siste)) break;
    deler.splice(-2);
  }
  return deler.join("").trim() || null;
}

/** Verdien etter en ledetekst: «Sted» og «Oslo» på hver sin linje, eller «Sted: Oslo». */
function etterLedetekst(linjer, ledetekst) {
  const alene = new RegExp(`^(?:${ledetekst}):?$`, "i"), samme = new RegExp(`^(?:${ledetekst}):\\s*(\\S.*)$`, "i");
  for (const [i, linje] of linjer.entries()) {
    const verdi = alene.test(linje) ? linjer[i + 1] : samme.exec(linje)?.[1];
    if (verdi && verdi.length <= 120) return verdi;
  }
  return null;
}

/** «Sørkedalsveien 150 A, 0754 Oslo» -> «Oslo». «OSLO» -> «Oslo». */
export function rensSted(sted) {
  if (!sted) return null;
  const s = (/\b\d{4}\s+(\p{L}[^,;]*)/u.exec(sted)?.[1] ?? sted).trim();
  return s === s.toUpperCase() ? s.toLowerCase().replace(/(?<!\p{L})\p{L}/gu, (b) => b.toUpperCase()) : s;
}

function stedFraJobb(jobb) {
  const steder = [jobb?.jobLocation].flat().map((l) => {
    const adresse = l?.address ?? l;
    return ren(typeof adresse === "string" ? adresse : adresse?.addressLocality || adresse?.addressRegion || l?.name);
  });
  return [...new Set(steder.map(rensSted).filter(Boolean))].slice(0, 3).join(", ") || null;
}


// ---------------------------------------------------------------- Stillingstype, kategori og område

export function normaliser(tekst) {
  return (tekst ?? "").normalize("NFC").replace(/[’‘ʼ`´]/g, "'").toLowerCase()
    .replace(/(?<![\p{L}\p{N}_])m\s*&\s*a(?![\p{L}\p{N}_])/gu, "m&a").replace(/\s+/g, " ").trim();
}

const TYPER = [   // [mønster i tittelen, stillingstype]
  [/(summer|sommer)\p{L}*[ -]?(intern|praktik)/u, "Sommerinternship"],
  [/sommerjobb|sommervikar|sommerstudent|summer (analyst|associate|job)/u, "Sommerjobb"],
  [/internship/u, "Internship"],
  [/praktik(ant|plads|ophold)?|praksisplass/u, "Praktik"],
  [/student|studiejob|studerende/u, "Studiejobb"],
  [/vikar/u, "Vikariat"], [/deltid|part-time/u, "Deltid"], [/engasjement/u, "Engasjement"], [/trainee|graduate/u, "Trainee"],
];
const EMPLOYMENT_TYPE = { INTERN: "Internship", PART_TIME: "Deltid", TEMPORARY: "Midlertidig", CONTRACTOR: "Engasjement", FULL_TIME: "Heltid" };
// «Intern revisor» og «intern service» betyr internal, ikke et internship.
const INTERN = /(?<!\p{L})interns?(?!\p{L})(?! (revis|kontrol|service|kommunik|it(?!\p{L})|audit|drift))/u;

function finnStillingstype(tittel, jobb, linjer) {
  const t = normaliser(tittel);
  const treff = TYPER.find(([m]) => m.test(t))?.[1];
  if (treff) return treff;
  const koder = [jobb?.employmentType].flat().map((k) => String(k).toUpperCase().replace(/[ -]/g, "_"));
  if (koder.includes("INTERN")) return "Internship";
  const felt = etterLedetekst(linjer, "Type ansettelse|Ansettelsesform|Ansættelsesform|Stillingstype|Employment type");
  if (felt) return felt.split(",")[0].trim();                          // «Vikariat, heltid 100%» -> «Vikariat»
  const kode = koder.find((k) => Object.hasOwn(EMPLOYMENT_TYPE, k));
  return kode ? EMPLOYMENT_TYPE[kode] : INTERN.test(t) ? "Internship" : null;
}

/** Samme regler som scraper/kategori.py. */
export function finnKategori(tittel, stillingstype) {
  const t = normaliser(tittel), type = normaliser(stillingstype);
  if (M.internship.test(`${t} ${type}`) || M.internType.test(type)) return "internship";
  if (M.deltid.test(type)) return "deltid";
  return M.intern.test(t) && !M.deltidTittel.test(t) ? "internship" : "deltid";
}

// Ordene i filters.yaml: hele ord, og * betyr «hvilke som helst bokstaver».
const ordmonster = (ord) => new RegExp("(?<![\\p{L}\\p{N}_])" + normaliser(ord).split("*")
  .map((d) => d.replace(/[\\^$.*+?()[\]{}|/]/g, "\\$&").replace(/ /g, "\\s+")).join("[\\p{L}\\p{N}_]*") + "(?![\\p{L}\\p{N}_])", "u");
const grupper = (liste) => liste.map(([omrade, ord]) => [omrade, ord.map(ordmonster)]);
const OMRADE_TITTEL = grupper(R.omradeTittel), OMRADE_SELSKAP = grupper(R.omradeSelskap), OMRADE_OPPGAVER = grupper(R.omradeOppgaver);

/** Området ut fra tittelen, ellers selskapet, ellers det området med flest ulike fagord i teksten (minst to). */
export function finnOmrade(tittel, selskap, tekst) {
  const forste = (liste, t) => liste.find(([, ord]) => ord.some((m) => m.test(t)))?.[0];
  const fraTittel = forste(OMRADE_TITTEL, normaliser(tittel)) ?? forste(OMRADE_SELSKAP, normaliser(selskap));
  if (fraTittel) return fraTittel;
  const t = normaliser(tekst);
  const [beste, antall] = OMRADE_OPPGAVER.map(([o, ord]) => [o, ord.filter((m) => m.test(t)).length])
    .reduce((a, b) => (b[1] > a[1] ? b : a), [null, 0]);
  return antall >= 2 ? beste : null;
}


// ---------------------------------------------------------------- Datoer («2026-12-21»)

const iso = (aar, mnd, dag) => {
  const a = Number(aar) < 100 ? Number(aar) + 2000 : Number(aar), d = new Date(Date.UTC(a, mnd - 1, dag));
  return d.getUTCMonth() === mnd - 1 && d.getUTCDate() === Number(dag) ? d.toISOString().slice(0, 10) : null;
};
const UKEDAGER = [/søndag|sunday/, /mandag|monday/, /tirsdag|tuesday/, /onsdag|wednesday/, /torsdag|thursday/, /fredag|friday/, /lørdag|saturday/];

/** Den første datoen i en normalisert tekst. Uten årstall brukes neste gang datoen kommer. */
function forsteDato(t, idag) {
  const treff = [];
  for (const m of t.matchAll(alle("datoTall"))) treff.push([m.index, iso(m.groups.y, Number(m.groups.mn), m.groups.d)]);
  for (const m of t.matchAll(alle("datoIso"))) treff.push([m.index, iso(m.groups.y, Number(m.groups.mn), m.groups.d)]);
  for (const m of t.matchAll(alle("datoOrd"))) treff.push([m.index, iso(m.groups.y, R.maneder[m.groups.mo], m.groups.d)]);
  for (const m of t.matchAll(alle("datoUtenAar"))) {
    const mnd = R.maneder[m.groups.mo], aar = Number(idag.slice(0, 4));
    const iAar = iso(aar, mnd, m.groups.d);
    let dato = iAar && iAar < idag ? iso(aar + 1, mnd, m.groups.d) : iAar;
    // «mandag 21. desember»: stemmer ikke ukedagen, er det en dato som allerede har vært.
    const ukedag = UKEDAGER.findIndex((u) => u.test(t.slice(Math.max(0, m.index - 10), m.index)));
    if (dato && ukedag >= 0 && new Date(dato).getUTCDay() !== ukedag) {
      dato = iAar && new Date(iAar).getUTCDay() === ukedag ? iAar : null;
    }
    treff.push([m.index, dato]);
  }
  return treff.filter(([, d]) => d).sort((a, b) => a[0] - b[0])[0]?.[1] ?? null;
}

/** validThrough -> dato i norsk tid. Midnatt norsk tid (oppgitt i UTC) betyr «ut dagen før», som hos Jobindex. */
export function tilDato(verdi) {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::[\d.]+)?\s*(Z|[+-]\d{2}:?\d{2})?)?$/.exec(String(verdi ?? "").trim());
  if (!m) return null;
  const somSkrevet = iso(m[1], Number(m[2]), m[3]);
  if (!m[6] || (m[4] === "00" && m[5] === "00")) return somSkrevet;
  const tid = new Date(verdi);
  if (Number.isNaN(tid.getTime())) return somSkrevet;
  const oslo = (d) => new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Oslo", dateStyle: "short", timeStyle: "short" }).format(d);
  return (oslo(tid).endsWith("00:00") ? oslo(new Date(tid.getTime() - 60000)) : oslo(tid)).slice(0, 10);
}

/** Leter etter «Søknadsfrist: …», «Søk senest …» o.l. i teksten. */
export function finnFrist(tekst, idag) {
  const t = normaliser(tekst);
  const ord = new RegExp(`${M.fristOrd.source}|søk senest|ansøg senest|frist for å søke`, "gu");
  for (const m of t.matchAll(ord)) {
    const vindu = t.slice(m.index + m[0].length, m.index + m[0].length + 80);
    if (M.lopende.test(vindu.slice(0, 30))) return { frist: null, lopende_frist: true };
    const dato = forsteDato(vindu, idag);
    if (dato) return { frist: dato, lopende_frist: false };
  }
  return { frist: null, lopende_frist: false };
}


// ---------------------------------------------------------------- Kort beskrivelse (samme metode som scraper/beskrivelse.py)

export const masker = (t) => t.replace(alle("epost"), "[e-post fjernet]").replace(alle("telefon"), "[telefon fjernet]");

function slaSammen(linjer) {
  const ut = [];
  for (const linje of linjer) {
    if (M.metadata.test(linje)) continue;
    const forrige = ut.at(-1);
    if (forrige && /^[.,:;!?)]/.test(linje)) ut[ut.length - 1] += linje;
    else if (forrige?.length > 60 && /^\p{Ll}/u.test(linje) && !/[.:;!?]$/.test(forrige)) ut[ut.length - 1] += " " + linje;
    else ut.push(linje);
  }
  return ut.map((l) => l.replace(/^[^\p{L}\p{N}_«"([]+/u, "")).filter(Boolean);
}

const setninger = (linje) => linje.split(/(?<=[.!?])(?<!(?<![\p{L}\p{N}_])[A-ZÆØÅ]\.)\s+(?=(?![a-zæøå])\p{L})/u);
const erOverskrift = (l) => l.length <= 40 && !/[.!]$/.test(l) && [M.oppgaver, M.omStillingen, M.nesteDel].some((m) => m.test(l));

function avsnitt(linjer, overskrift) {
  for (const [i, linje] of linjer.entries()) {
    if (linje.length > 70 || linje.endsWith(".") || !overskrift.test(linje)) continue;
    const deler = [];
    for (const neste of linjer.slice(i + 1)) {
      if (neste.length <= 70 && !neste.endsWith(".") && M.nesteDel.test(neste)) break;
      deler.push(neste);
    }
    if (deler.length) return deler;
  }
  return [];
}

function fraArbeidet(linjer) {
  const s = linjer.flatMap(setninger).filter((x) => !x.endsWith("?"));
  const i = s.findIndex((x) => x.length > 40 && M.omArbeidet.test(x));
  return i < 0 ? [] : s.slice(i);
}

const IKKE_NAVN = new Set(R.ikkeNavn);

/** To ukjente ord med stor forbokstav etter hverandre («Kari Nordmann») kan være et navn. */
function harNavn(setning, kjente) {
  for (const m of setning.matchAll(alle("storeOrd"))) {
    const etter = setning.slice(m.index + m[0].length);
    if (/\s(AS|ASA|AB|SA|KF|SF|LLP)$/.test(m[0]) || etter.search(M.selskapEtter) === 0) continue;
    const ukjente = [...m[0].matchAll(alle("stortOrd"))].map(([o]) => o.toLowerCase()).filter((o) => !IKKE_NAVN.has(o) && !kjente.has(o));
    if (ukjente.length >= 2) return true;
  }
  return false;
}

function settSammen(liste, maks) {
  let tekst = "";
  for (let s of liste) {
    s = s.replace(/^[ ;,]+|[ ;,]+$/g, "");
    if (!s) continue;
    const skille = !tekst ? "" : /[.!?:]$/.test(tekst) ? " " : "; ";
    if (tekst.length + skille.length + s.length > maks) {
      if (tekst.length < Math.floor(maks / 3)) {           // for lite til å stå alene: ta med starten av setningen
        const kort = s.slice(0, maks - tekst.length - skille.length - 2);
        tekst += skille + (kort.includes(" ") ? kort.slice(0, kort.lastIndexOf(" ")) : kort).replace(/[ ,;:–-]+$/, "") + " …";
      }
      break;
    }
    tekst += skille + s;
  }
  return tekst.replace(/[ :;]+$/, "");
}

/** Maks 300 tegn om arbeidsoppgavene, uten navn, e-post eller telefonnummer. "" hvis vi ikke har noe.
 *  Finner vi ikke oppgavene, brukes «reserve» (på nettsider: sammendraget, så ikke menyer blir med). */
export function kortBeskrivelse(raaLinjer, { tittel, selskap, sted }, reserve = raaLinjer, maks = R.maksTegn) {
  const gjorKlar = (l) => slaSammen(masker(l.join("\n")).split("\n"));
  const linjer = gjorKlar(raaLinjer);
  const kjente = new Set([...`${selskap ?? ""} ${tittel ?? ""} ${sted ?? ""}`.matchAll(/\p{L}+/gu)].map(([o]) => o.toLowerCase()));
  let beste = "";
  for (const deler of [avsnitt(linjer, M.oppgaver), avsnitt(linjer, M.omStillingen), fraArbeidet(linjer), gjorKlar(reserve)]) {
    const tekst = settSammen(deler.flatMap(setninger)
      .filter((s) => !erOverskrift(s) && !M.kontakt.test(s) && !harNavn(s, kjente)), maks);
    if (tekst.length >= R.minTegn) return tekst;
    if (tekst.length > beste.length) beste = tekst;
  }
  return beste;
}


// ---------------------------------------------------------------- Hele siden

const kutt = (v, maks) => (v ? masker(v).slice(0, maks).trim() || null : null);

/** Alle feltene i skjemaet. idag = «2026-12-17» (norsk tid), brukes når fristen står uten årstall. */
export function tolkSide(html, adresse, idag) {
  const vert = new URL(adresse).hostname.toLowerCase(), jobindex = /(^|\.)jobindex\.dk$/.test(vert);
  const jobb = finnJobPosting(html), meta = metafelt(html);
  let linjer = tilLinjer(annonsedel(html, jobindex));
  const slutt = linjer.findIndex((l) => LIGNENDE.test(l));
  if (slutt > 0) linjer = linjer.slice(0, slutt);
  const klasse = (navn) => ren(new RegExp(`class="${navn}"[^>]*>([\\s\\S]*?)</(?:div|span)>`).exec(html)?.[1]);

  const tittel = ren(jobb?.title)
    ?? rensTittel(meta["og:title"] || ren(/<title[^>]*>([^<]*)/i.exec(html)?.[1]), vert, meta["og:site_name"]);
  const arbeidsgiver = [jobb?.hiringOrganization].flat()[0];
  const selskap = ren(typeof arbeidsgiver === "string" ? arbeidsgiver : arbeidsgiver?.name)
    ?? (jobindex ? klasse("jix-toolbar-top__company")
      : etterLedetekst(linjer, "Arbeidsgiver|Arbejdsgiver|Selskap|Bedrift|Virksomhed|Firma|Employer|Company"));
  const sted = stedFraJobb(jobb) ?? rensSted(jobindex ? klasse("jix_robotjob--area")
    : etterLedetekst(linjer, "Sted|Arbeidssted|Arbejdssted|Lokasjon|Location"));

  // Noen sider legger bare et kort sammendrag i de strukturerte dataene. Da brukes teksten på siden.
  const fraJobb = typeof jobb?.description === "string" ? tilLinjer(avkod(jobb.description)) : [];
  const fraNav = vert === "arbeidsplassen.nav.no" ? navTekst(html) : [];
  const annonse = fraJobb.join("").length > 200 || !linjer.length ? fraJobb : fraNav.length ? fraNav : linjer;
  const tekst = [...fraJobb, ...linjer].join("\n");

  const validThrough = tilDato(jobb?.validThrough);
  const frist = validThrough ? { frist: validThrough, lopende_frist: false } : finnFrist(tekst, idag);
  const oppstart = tilDato(jobb?.jobStartDate)
    ?? etterLedetekst(linjer, "Oppstart|Ønsket oppstart|Oppstartsdato|Tiltredelse|Startdato|Tiltrædelse|Start date");
  const stillingstype = finnStillingstype(tittel, jobb, linjer);
  const sammendrag = fraJobb.length ? fraJobb : [meta["og:description"] || meta.description || ""];

  return {
    tittel: kutt(tittel, 300), selskap: kutt(selskap, 200), sted: kutt(sted, 100), ...frist,
    oppstart: kutt(oppstart, 100), stillingstype: kutt(stillingstype, 80),
    omrade: finnOmrade(tittel, selskap, annonse.join("\n")),
    kategori: tittel ? finnKategori(tittel, stillingstype) : null,
    kort_beskrivelse: kortBeskrivelse(annonse, { tittel, selskap, sted }, sammendrag) || null,
  };
}
