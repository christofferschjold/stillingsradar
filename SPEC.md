# Oppskrift: Stillingsradar Oslo

## Formål

En nettside som samler stillingsannonser i Oslo som jeg er kvalifisert for, og som sorterer dem slik at det jeg må søke på først ligger øverst. Nettsiden oppdaterer seg selv to ganger i døgnet.

## Profil

Profilen står i PROFIL.md (lokal, ikke i repoet). Nøkkelordreglene som bygger på profilen, står i config/filters.yaml.

## Hvilke stillinger som skal med

**Ta med:**

- Sommerinternships, sommerjobber og sommerstudentstillinger 2027.
- Vinterinternships.
- Andre jobber, vikariater og midlertidige stillinger der arbeidsperioden ligger mellom slutten av desember 2026 / starten av januar 2027 og slutten av februar 2027.
- Alle bransjer og roller jeg er kvalifisert for, ikke bare finans, revisjon, rådgivning og analyse. Også mindre ettertraktede stillinger der jeg har større sjanse til å nå gjennom.

**Sted:** Kun Oslo (eller «hele Norge» der Oslo er et mulig arbeidssted).

**Utelukk:**

- Digital markedsføring og ren markedsføring, inkludert sosiale medier og innholdsproduksjon.
- Stillinger jeg ikke er kvalifisert for, for eksempel stillinger som krever fullført master, ingeniør-, IT-utviklings-, helse- eller juridisk utdanning.
- Faste stillinger og langvarige deltidsstillinger utover februar 2027.
- Vikariater og midlertidige stillinger (ikke sommer- eller vinterinternship) der sluttdatoen er etter 28. februar 2027.

**Usikre tilfeller:** Ta dem med, men gi dem merket «Sjekk krav». Eksempler:

- Annonsen er bare åpen for studenter på et bestemt studieår.
- Graduate-, nyutdannet- og traineestillinger (ofte med fast oppstart etter endt utdanning). De utelukkes ikke, men merkes, slik config/filters.yaml gjør.
- Vikariater og midlertidige stillinger (ikke sommer- eller vinterinternship) der ingen dato for arbeidsperioden er oppgitt.
- Tilkallings- og ringevikarer med arbeidsperiode etter februar 2027. De utelukkes ikke, fordi jeg selv kan velge når jeg jobber.
- Stedet er usikkert eller mangler.

## Kilder

| Kilde | Lenke | Merknad |
| --- | --- | --- |
| Internship Norge | https://internshipnorge.no/ | Frist, type og sted står i listen. Oppstart og bransje må hentes fra annonsesiden. Har duplikater. |
| Næringslivsutvalget NHHS | https://www.nu.nhhs.no/jobs/ | Frist står i listen. Type, sted og oppstart må hentes fra annonsesiden. Mange irrelevante annonser. |
| NNU CBS | https://nnu-cbs.dk/nyheter/ | Nyeste først, merket «Aktiv» eller «Utgått». Ta bare med «Aktiv». Frist og sted står bare på annonsesiden. |
| NAV / arbeidsplassen.no | Åpent stillingsfeed-API (pam-stilling-feed.nav.no) | Gir frist og full tekst direkte. Filtreres lokalt på Oslo og søkeordene internship, sommerjobb, sommerstudent, vikar, midlertidig og student. |

**Utelatt:**

- FINN Jobb. Vilkårene tillater ikke automatisk innhenting. Dekkes i stedet av lagrede søk med e-postvarsel på FINN.
- Bindeleddet. Siden kan ikke leses automatisk (krever JavaScript, og /jobs/ gir feilmelding), og den er rettet mot Indøk-studenter ved NTNU.

## Oppdatering

- To ganger daglig i norsk tid (Europe/Oslo): **omtrent kl. 00:30 og kl. 13:00**. Tidene er omtrentlige fordi GitHub Actions kan forsinke planlagte kjøringer.
- Ved hver oppdatering:
  1. Hent annonser fra alle kildene.
  2. Sorter bort åpenbart uaktuelle titler. Åpne deretter annonsesiden for resten (med mellomlagring, så hver side hentes bare én gang), fordi filtreringen trenger hele annonseteksten.
  3. Vurder om jeg er kvalifisert med nøkkelordregler (config/filters.yaml), ut fra profilen og reglene over.
  4. Fjern duplikater (samme selskap og tittel på tvers av kilder, etter normalisering).
  5. Fjern utløpte annonser og annonser som ikke lenger finnes hos kilden. Annonser jeg har huket av som søkt eller krysset ut, vises fortsatt i sine seksjoner fra et lagret øyeblikksbilde.
  6. Lagre og vis «Sist oppdatert: dato, kl.» øverst på siden.

## Sortering

1. **Frist innen 7 dager:** Øverst, tidligste frist først.
2. **Løpende frist:** Deretter, med merket «Søk snarest». Mest relevante først.
3. **Øvrig fast frist:** Tidligste frist først.
4. **Ingen frist oppgitt:** Nederst.
5. **Utløpt frist:** Fjernes automatisk fra hovedlisten. Er annonsen huket av som søkt, vises den fortsatt under «Søkt».

Felles regler:

- Fristen regnes med dato og klokkeslett. Mangler klokkeslett, regnes det som kl. 23:59.
- Ved lik frist kommer den mest relevante annonsen først.
- «Innen 7 dager» regnes fra tidspunktet siden vises. Nettsiden sorterer derfor på nytt når den lastes, fordi jobs.json bare oppdateres to ganger i døgnet.

## Annonsekort

Hver annonse vises som et kort med:

- **Tittel** (stor skrift)
- **Selskap**
- **Stillingstype** (sommerinternship, vinterinternship, sommerjobb, vikariat osv.)
- **Område**, utledet fra relevansgruppen med høyest vekt i config/filters.yaml: «Finans, revisjon og rådgivning», «Bank, risiko og logistikk» eller «Enklere stillinger»
- **Sted**
- **Oppstart**
- **Søknadsfrist**, skrevet som «21. desember 2026, kl. 12:00» (uten klokkeslett vises bare datoen)
- **Nedtelling:** Er det under 24 timer igjen, vises «I dag, kl. 12:00» eller «I morgen, kl. 12:00». Ellers vises kalenderdager, for eksempel «3 dager igjen». Fargen viser hvor mye det haster: rød ved 2 dager eller mindre, oransje ved 7 dager eller mindre, ellers nøytral.
- **Kilde** (for eksempel «Internship Norge»)
- **«Ny»-merke** på annonser som har kommet siden mitt forrige besøk (huskes per enhet)
- **«Sjekk krav»-merke** der det er relevant
- **Knapp: «Se annonse»**, som åpner den originale annonsen

Informasjon som mangler, vises som «Ikke oppgitt».

**To firkanter på hvert kort:**

- **Hake (✓):** Lyser lysegrønt når musepekeren holdes over. Klikk flytter annonsen til seksjonen «Søkt».
- **Kryss (✗):** Lyser lyserødt når musepekeren holdes over. Klikk flytter annonsen til seksjonen «Krysset ut», og den kommer ikke tilbake i hovedlisten.

Begge kan angres ved å klikke på nytt. Avhukingene lagres slik at de er de samme på PC og mobil. Sammen med avhukingen lagres et øyeblikksbilde av annonsen, så den vises selv etter at den er borte fra kilden.

## Layout

- Rent og ryddig: lys bakgrunn, god luft, én dempet aksentfarge, moderne skrift.
- Toppen: tittel, «Sist oppdatert» og antall aktuelle annonser.
- Tre seksjoner: **Aktuelle** (hovedlisten), **Søkt** og **Krysset ut** (sammenfoldet nederst).
- Fungerer på både PC og mobil.
- Alt på norsk.

## Teknisk løsning

- Nettsiden er en statisk side på GitHub Pages (offentlig repo) som leser annonsene fra filen docs/jobs.json. Avhukingene lagres i en gratis Supabase-database med innlogging, slik at de synkes mellom PC og mobil.
- Supabase-tabell: `job_status(user_id uuid default auth.uid(), job_id text, status text check in ('sokt','krysset_ut'), job jsonb, updated_at timestamptz default now(), primary key (user_id, job_id))`, med RLS for select/insert/update/delete på egne rader. Kolonnen `job` er øyeblikksbildet av annonsen.
- Et Python-skript kjøres av GitHub Actions omtrent kl. 00:30 og kl. 13:00 norsk tid. Det henter, filtrerer og sorterer annonsene og oppdaterer docs/jobs.json. Workflowen gjør også et lite kall mot Supabase, så gratisprosjektet ikke pauses.

## Senere utvidelser (ikke nå)

- Stillinger i København.
- Varsler på mobilen.
