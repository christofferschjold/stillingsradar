// Supabase Edge Function «hent-annonse»: henter én annonse og returnerer feltene til skjemaet.
// Kalles fra «+ Legg til stilling» når du trykker «Hent». Selve lesingen av siden skjer i tolk.js.
// Bruker ingen hemmelige nøkler: innloggingen sjekkes med den offentlige nøkkelen og ditt eget token.

import { sjekkLenke, tolkSide } from "./tolk.js";

const NETTSIDEN = "https://christofferschjold.github.io";
const USER_AGENT = "Stillingsradar/0.1 (personlig, ikke-kommersiell oversikt over stillingsannonser)";
const MAKS_BYTE = 3_000_000;
const MAKS_SEKUNDER = 15;

function svar(data: unknown, status = 200, req?: Request): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      // Bare nettsiden din får lese svaret i en nettleser.
      "Access-Control-Allow-Origin": NETTSIDEN,
      "Access-Control-Allow-Methods": "POST, OPTIONS",
      "Access-Control-Allow-Headers": req?.headers.get("Access-Control-Request-Headers")
        ?? "authorization, apikey, content-type, x-client-info",
      "Vary": "Access-Control-Request-Headers",
    },
  });
}

/** Spør Supabase om tokenet (JWT) tilhører en innlogget bruker. Registrering er slått av, så det er bare deg. */
async function erInnlogget(req: Request): Promise<boolean> {
  const token = req.headers.get("Authorization") ?? "", nokkel = req.headers.get("apikey") ?? "";
  if (!/^Bearer \S+$/.test(token) || !nokkel) return false;
  const r = await fetch(`${Deno.env.get("SUPABASE_URL")}/auth/v1/user`, {
    headers: { Authorization: token, apikey: nokkel },
    signal: AbortSignal.timeout(10_000),
  });
  if (!r.ok) {
    await r.body?.cancel();
    return false;
  }
  const bruker = await r.json();
  return bruker?.role === "authenticated" && !bruker.is_anonymous;
}

/** Leser svaret, men stopper hvis siden er uvanlig stor. */
async function lesTekst(r: Response): Promise<string> {
  const biter: BlobPart[] = [];
  let antall = 0;
  if (r.body) {
    for await (const bit of r.body) {
      antall += bit.length;
      if (antall > MAKS_BYTE) throw new Error("Siden er for stor");
      biter.push(bit);
    }
  }
  const data = new Uint8Array(await new Blob(biter).arrayBuffer());
  const start = new TextDecoder("latin1").decode(data.slice(0, 2000));
  const tegnsett = /charset=["']?([\w-]+)/i.exec(r.headers.get("Content-Type") ?? "")
    ?? /<meta[^>]+charset=["']?([\w-]+)/i.exec(start);
  try {
    return new TextDecoder(tegnsett?.[1] ?? "utf-8").decode(data);
  } catch {                                             // ukjent tegnsett
    return new TextDecoder().decode(data);
  }
}

/** Henter siden én gang. Videresendinger følges her, så hver ny adresse også blir sjekket. */
async function hentSide(start: URL): Promise<{ html: string; url: URL } | { beskjed: string }> {
  let url = start;
  const signal = AbortSignal.timeout(MAKS_SEKUNDER * 1000);
  for (let hopp = 0; hopp <= 5; hopp++) {
    const r = await fetch(url, {
      redirect: "manual",
      signal,
      headers: {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "nb,da;q=0.8,en;q=0.6",
      },
    });
    const videre = r.headers.get("Location");
    if (r.status >= 300 && r.status < 400 && videre) {
      await r.body?.cancel();
      const neste = sjekkLenke(new URL(videre, url).href);
      if (!neste.url) return { beskjed: neste.feil! };
      url = neste.url;
      continue;
    }
    if (!r.ok || !/html/i.test(r.headers.get("Content-Type") ?? "")) {
      await r.body?.cancel();
      return {
        beskjed: [404, 410].includes(r.status)
          ? "Fant ikke annonsen. Den kan være fjernet. Fyll ut feltene selv."
          : "Siden kunne ikke hentes. Fyll ut feltene selv.",
      };
    }
    return { html: await lesTekst(r), url };
  }
  return { beskjed: "Siden kunne ikke hentes. Fyll ut feltene selv." };
}

export async function behandle(req: Request): Promise<Response> {
  if (req.method === "OPTIONS") return svar({}, 200, req);
  if (req.method !== "POST") return svar({ beskjed: "Bruk POST." }, 405);
  try {
    if (!await erInnlogget(req)) return svar({ beskjed: "Du må være innlogget." }, 401);
  } catch {
    return svar({ beskjed: "Kunne ikke sjekke innloggingen. Prøv igjen." }, 503);
  }

  let lenke = "";
  try {
    lenke = String((await req.json())?.url ?? "").slice(0, 2000);
  } catch { /* tom lenke gir feilmelding under */ }
  const sjekk = sjekkLenke(lenke);
  if (!sjekk.url) return svar({ hentet: false, url: lenke, beskjed: sjekk.feil });

  try {
    const side = await hentSide(sjekk.url);
    if ("beskjed" in side) return svar({ hentet: false, url: lenke, beskjed: side.beskjed });
    const idag = new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Oslo" }).format(new Date());
    const felt = tolkSide(side.html, side.url.href, idag);
    if (!felt.tittel) {
      return svar({ hentet: false, url: lenke, beskjed: "Fant ingen annonse på siden. Fyll ut feltene selv." });
    }
    return svar({ hentet: true, url: lenke, felt });
  } catch (feil) {
    console.error("Henting feilet:", feil instanceof Error ? feil.message : feil);
    return svar({ hentet: false, url: lenke, beskjed: "Siden kunne ikke hentes. Fyll ut feltene selv." });
  }
}

if (import.meta.main) Deno.serve(behandle);
