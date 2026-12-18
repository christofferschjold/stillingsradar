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
- Bare stillinger som bygger karrieren min innen det jeg studerer: finans, revisjon, regnskap, rådgivning, analyse, forretningsutvikling, bank, logistikk og innkjøp.

**Prinsipp:** Heller få og gode stillinger enn mange middelmådige. Ved tvil skal stillingen ut.

**Hovedregel (fagområdet):** Selve stillingen må være innen finans, revisjon, regnskap og controlling, rådgivning, analyse eller forretningsutvikling. At noe er et internship eller en studiejobb, er ikke nok. Annonsen slipper gjennom når ett av disse stemmer:

- Tittelen har et sterkt fagord fra `karriereord` (f.eks. regnskap, revisjon, finans, controller, audit). «Konsulent» må stå som et helt ord, så «førstekonsulent» treffer ikke.
- Tittelen har et svakt fagord (`svake_tittelord`: rådgiver, konsulent, strategi, analyse …), og annonseteksten nevner minst to ulike ord fra `oppgaveord`.
- Det er et internship hos et selskap som lever av faget (`kjerneomrader`: revisjon, finans og investering, rådgivning). Hos andre relevante selskaper og bransjer må oppgavene vise faget.

Usikre tilfeller skal ut. De står i forkastet-rapporten med «Usikkert fagområde: …». Marketing, kommunikasjon, salg, HR, IT, jus, bistand, logistikk, butikk, undervisning, design og administrasjon er alltid ute. «Sekretariat» i tittelen er ute, med mindre tittelen også har et tydelig fagord.

**Unntak for internships:** Internships, sommerstudent-, vinterinternship- og praksisstillinger slipper gjennom uten fagord i tittelen hvis kildens bransje er økonomi, finans eller rådgivning, eller hvis selskapet står i listen `relevante_selskaper` (Big Four og andre revisjonsselskaper, strategi- og rådgivningsselskaper, banker, investeringsselskaper, store energi- og industriselskaper).

**Sted:** Kun Oslo (eller «hele Norge» der Oslo er et mulig arbeidssted).

**Utelukk:**

- Digital markedsføring og ren markedsføring, inkludert sosiale medier og innholdsproduksjon.
- Stillinger jeg ikke er kvalifisert for, for eksempel stillinger som krever fullført master, ingeniør-, IT-utviklings-, helse- eller juridisk utdanning.
- Faste stillinger og langvarige deltidsstillinger utover februar 2027. Oppgir kilden selv at stillingen er fast (NAV: «Fast»), utelukkes den.
- Stillinger uten fagord i tittelen (se hovedregelen over), for eksempel tilkallingsvikar, ekstrahjelp, kundeservice, renhold og butikk.
- Design, UX, journalistikk og redaksjon, kokk og bartender.
- IT- og tekniske stillinger (titler med «IT-», data science, data & AI, subsurface, software, geologi, machine learning), også hos selskaper i `relevante_selskaper`.
- Vikariater og midlertidige stillinger (ikke sommer- eller vinterinternship) der sluttdatoen er etter 28. februar 2027.

**Usikre tilfeller:** Ta dem med, men gi dem merket «Sjekk krav». Eksempler:

- Annonsen er bare åpen for studenter på et bestemt studieår.
- Graduate-, nyutdannet- og traineestillinger (ofte med fast oppstart etter endt utdanning). De utelukkes ikke, men merkes, slik config/filters.yaml gjør.
- Vikariater og midlertidige stillinger (ikke sommer- eller vinterinternship) der ingen dato for arbeidsperioden er oppgitt.
- Stedet er usikkert eller mangler.
- Brede sommerinternships (flere prosjekter hos samme arbeidsgiver, f.eks. BAMA, Statsbygg, Oslobygg): med når minst ett prosjekt eller én fagretning i annonsen er innen fagområdene (`bredt_sommerinternship`), ellers ute. Området er «Flere fagområder», og «Sjekk krav» viser linja som ga treff.

Merket «Sjekk krav» forklarer hvorfor i et lite tooltip (ved hover, og ved trykk på mobil), f.eks. «Nevner utdanningskrav eller studieår: «master»». Forklaringene er gruppenavnene i `sjekk_krav` i config/filters.yaml.

## Kilder

| Kilde | Lenke | Merknad |
| --- | --- | --- |
| Internship Norge | https://internshipnorge.no/ | Frist, type og sted står i listen. Oppstart og bransje må hentes fra annonsesiden. Har duplikater. |
| Næringslivsutvalget NHHS | https://www.nu.nhhs.no/jobs/ | Frist står i listen. Type, sted og oppstart må hentes fra annonsesiden. Mange irrelevante annonser. |
| NNU CBS | https://nnu-cbs.dk/nyheter/ | Nyeste først, merket «Aktiv» eller «Utgått». Ta bare med «Aktiv». Frist og sted står bare på annonsesiden. |
| NAV / arbeidsplassen.no | Åpent stillingsfeed-API (pam-stilling-feed.nav.no) | Gir frist og full tekst direkte. Filtreres lokalt på Oslo og søkeordene internship, sommerjobb, sommerstudent, vikar, midlertidig og student. |
| LinkedIn (e-postvarsel) og FINN (e-postvarsel) | Mine jobbvarsler i Gmail (etiketten «LINKEDIN / FINN») | Se «E-postvarsler» under. Begge byene. LinkedIn- og FINN-sidene åpnes aldri. |

**E-postvarsler** (scraper/epost.py, scraper/sources/epostvarsler.py, scraper/arbeidsgiver.py):

- Hver kjøring leser e-postene fra de siste 3 dagene i etiketten via IMAP (imap.gmail.com), med GitHub-hemmelighetene `GMAIL_USER` og `GMAIL_APP_PASSWORD`. Bare lesetilgang: mappa åpnes skrivebeskyttet, og innholdet hentes uten å merke e-posten som lest. Ingenting slettes, flyttes eller endres.
- Avsender fra linkedin.com (jobbvarsler) går til LinkedIn-tolkeren, avsender fra finn.no (jobbvarsler) til FINN-tolkeren. Andre e-poster i etiketten (FINN Torget, kvitteringer, meldinger) leses ikke videre. Fra hver stilling hentes tittel, selskap, sted og lenke. Lenkene renses til `https://www.linkedin.com/jobs/view/<id>` og `https://www.finn.no/job/ad/<id>`.
- Stedet sorterer stillingen til Oslo (Oslo-området, også Bærum, Lysaker, Asker o.l.) eller København (Storkøbenhavn, også Frederiksberg, Ballerup, Hvidovre, Taastrup o.l., selv om LinkedIn skriver «København, Midtjylland»). Andre steder droppes.
- Ingen e-postinnhold lagres. data/epostvarsler.json har bare de ferdige stillingsfeltene, detaljene vi fant, og en SHA-256-hash av Message-ID for behandlede e-poster. Stillinger huskes til fristen går ut, eller 30 dager etter siste varsel når fristen ikke er kjent.
- **Relevans** (`vurder_epost` i filtrering.py, ordene i seksjonen `epostvarsler` i filters.yaml): jeg har allerede filtrert selv i varslene, så alle e-poststillinger i Oslo-området og Storkøbenhavn kommer med, uten krav om fagord eller selskap. Bare stillinger som tydelig er i et annet fag tas ut: humanitære organisasjoner, NGO-er og bistand, ingeniør- og naturfag, IT-utvikling og systemmodernisering, jus, og stillinger der salg, kundeservice/customer success eller markedsføring er hovedfunksjonen. Krav om fullført master eller flere års erfaring (også «senior» i tittelen) tar også stillingen ut. Ved tvil: med, med «Sjekk krav». De vanlige kildene beholder de strenge reglene. Alle fjernede står med grunn i forkastet-rapporten. Stillingstype (fra tittelen), område og kategori settes med de vanlige reglene. Dedup mot alle andre kilder og mot hverandre; finnes samme stilling hos NAV eller Jobindex, vises den versjonen.
- **Detaljer** (frist, løpende frist, oppstart, kort beskrivelse), første sikre treff: (a) NAV (Oslo: en indeks over aktive annonser i Oslo-området, data/nav_indeks.json, oppdatert av den vanlige feed-lesingen) eller Jobindex-treffene fra samme kjøring (København, ingen ekstra kall). (b) Arbeidsgiverens egen stillingsliste: adressen i config/karrieresider.yaml, ellers offentlige lister hos Greenhouse, Lever, SmartRecruiters og Teamtailor, og karrieresiden på selskapets eget domene. robots.txt sjekkes for hvert nettsted. Ingen søkemotorer. Et treff er sikkert bare når tittelen stemmer tydelig og siden hører til selskapet. (c) Funnet liste lagres i config/karrieresider.yaml (der kan jeg også legge inn selskaper selv).
- Funnet: kortet viser i tillegg «Se annonse hos arbeidsgiver». Ikke funnet: frist «Ikke oppgitt» og merket «Sjekk frist»; selskapet står under «Fant ikke karriereside» i forkastet-rapporten. Oppslag gjøres bare for stillinger som er nye eller mangler detaljer, maks 12 hos arbeidsgivere per kjøring, og et selskap uten treff prøves igjen etter 7 dager.
- Stillingslister som bare vises med JavaScript: gir vanlig henting ikke stillingen, åpnes den samme lista (og annonsen) i headless Chromium (Playwright, scraper/nettleser.py). Samme regler: robots.txt, samme User-Agent og pause, LinkedIn/FINN blokkeres også inne i nettleseren, og bare sikre treff brukes. Maks 30 sider i nettleseren per kjøring. Chromium caches i workflowen.
- Mangler hemmelighetene, eller feiler innloggingen, får kildene status «hoppet over», stillingene vi har fra før vises fortsatt, og resten av kjøringen går som vanlig. «Hoppet over» regnes ikke som feil i `meta.alle_kilder_ok` eller i helsesjekken i workflowen.
- Manuell kjøring uten en kilde: `gh workflow run update.yml -f hopp_over=jobindex`. Kilden får status «hoppet over», og annonsene fra forrige kjøring beholdes.

**Utelatt:**

- FINN Jobb. Vilkårene forbyr automatisk innhenting uten skriftlig tillatelse, så FINN skal ikke scrapes. Dekkes i stedet av lagrede søk med e-postvarsel på FINN (kilden «FINN (e-postvarsel)» over), og av knappen «+ Legg til stilling» på nettsiden (se under).

**Legg til stilling selv:** Over lista vises knappen «+ Legg til stilling». Første steg er bare lenken og knappen «Hent». Da leser Supabase Edge Function-en `hent-annonse` annonsen, og skjemaet vises ferdig utfylt: tittel, selskap, lenke, frist (dato eller «løpende»), sted, oppstart, stillingstype, kategori, område og kort beskrivelse. Felt som ikke ble funnet, står tomme, og en beskjed sier hvilke. Stillingene lagres i Supabase-tabellen `manuelle_jobber` (supabase/manuelle_jobber.sql, bare egne rader). De blandes inn i lista og sorteres som de andre, får merket «Lagt til selv», ✓ og ✗ virker på dem, og de forsvinner når fristen har gått ut.

**hent-annonse** (supabase/functions/hent-annonse): bare for innlogget bruker. Henter siden én gang med tydelig User-Agent. Leser først JSON-LD (JobPosting), så og:title og faste felt, så teksten. Reglene for område, kategori og beskrivelse kopieres fra config/ og scraper/ med `python -m scraper.lag_regler_js`. LinkedIn og FINN hentes aldri: der returneres bare en beskjed om å fylle ut selv. Ingen AI-API og ingen hemmelige nøkler.
- Bindeleddet. Siden kan ikke leses automatisk (krever JavaScript, og /jobs/ gir feilmelding), og den er rettet mot Indøk-studenter ved NTNU.

## Oppdatering

- To ganger daglig i norsk tid (Europe/Oslo): **omtrent kl. 00:07 og kl. 12:37**. Tidene er omtrentlige fordi GitHub Actions kan forsinke planlagte kjøringer. De er lagt utenom hel og halv time, når køen hos GitHub er lengst.
- Ved hver oppdatering:
  1. Hent annonser fra alle kildene.
  2. Sorter bort åpenbart uaktuelle titler. Åpne deretter annonsesiden for resten (med mellomlagring, så hver side hentes bare én gang), fordi filtreringen trenger hele annonseteksten.
  3. Vurder om jeg er kvalifisert med nøkkelordregler (config/filters.yaml), ut fra profilen og reglene over.
  4. Fjern duplikater (samme selskap og tittel på tvers av kilder, etter normalisering).
  5. Fjern utløpte annonser og annonser som ikke lenger finnes hos kilden. Annonser jeg har huket av som søkt eller krysset ut, vises fortsatt i sine seksjoner fra et lagret øyeblikksbilde.
  6. Lagre og vis «Sist oppdatert: dato, kl.» øverst på siden. jobs-fila får `meta.alle_kilder_ok` (true bare når alle kildene svarte).
  7. Skriv docs/nye_<by>.json med annonsene som er nye i denne kjøringen (tittel, selskap, stillingstype, område, sted, frist, lenke, når den ble sett første gang og en kort beskrivelse, og et generert-tidspunkt). Den korte beskrivelsen er maks 300 tegn fra annonseteksten, helst om arbeidsoppgavene, uten navn, e-postadresser og telefonnumre (scraper/beskrivelse.py). Den brukes til et varsel på mobilen etter hver oppdatering (kl. 00:07 og 12:37). docs/nye_<by>_24t.json har samme format, men tar med alle annonser sett første gang de siste 24 timene, nyeste først.
  8. Skriv data/forkastet_<by>.md (gitignorert) med alle forkastede annonser: tittel, selskap, kilde, lenke og regelen som stoppet dem. «Nesten kvalifiserte» (stoppet av bare én regel) står øverst, så jeg kan se hva filteret misser.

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
- **«Lagt ut i dag»**, **«Lagt ut i går»** eller **«Lagt ut for X dager siden»**: kildens publiseringsdato når den finnes (Internship Norge, NAV, NNU CBS), ellers når annonsen ble sett første gang. For stillinger jeg har lagt til selv: datoen jeg la dem inn.
- **Stillingstype** (internship, sommerjobb, vikariat osv.). «Internship» når tittelen inneholder internship, summer intern, sommerintern eller «intern» som eget ord, men ikke internrevisor, internrevisjon, internkontroll, internasjonal eller «intern revisjon/IT».
- **Område** (f.eks. Revisjon, Økonomi og regnskap, Finans og investering, Bank og risiko, Rådgivning og strategi, Analyse, Forretningsutvikling). Hentes fra fagordet i tittelen, ellers fra selskapet i `relevante_selskaper`, ellers fra arbeidsoppgavene.
- **Sted**
- **Oppstart**
- **Søknadsfrist**, skrevet som «21. desember 2026, kl. 12:00» (uten klokkeslett vises bare datoen)
- **Nedtelling:** Er det under 24 timer igjen, vises «I dag, kl. 12:00» eller «I morgen, kl. 12:00». Ellers vises kalenderdager, for eksempel «3 dager igjen». Fargen viser hvor mye det haster: rød ved 2 dager eller mindre, oransje ved 7 dager eller mindre, ellers nøytral.
- **«Ny»-merke** på annonser som har kommet siden mitt forrige besøk (huskes per enhet)
- **«Sjekk krav»-merke** der det er relevant, med forklaring i et tooltip
- **«Lagt til selv»-merke** på stillinger jeg har lagt til
- **«Sjekk frist»-merke** (samme stil som «Sjekk krav») på stillinger fra e-postvarslene der fristen ikke ble funnet
- **Knapp: «Se annonse»**, som alltid åpner den originale annonsen i en ny fane
- **Knapp: «Se annonse hos arbeidsgiver»** på stillinger fra e-postvarslene når arbeidsgiverens egen annonse ble funnet (eller «Se annonse hos NAV / arbeidsplassen.no» / «… hos Jobindex»)

Feltnavnene (Stillingstype, Område, Sted, Oppstart, Søknadsfrist) står i fet skrift. Ingenting står i kursiv.

Informasjon som mangler, vises som «Ikke oppgitt».

**To firkanter på hvert kort:**

- **Hake (✓):** Lyser lysegrønt når musepekeren holdes over. Klikk flytter annonsen til seksjonen «Søkt».
- **Kryss (✗):** Lyser lyserødt når musepekeren holdes over. Klikk flytter annonsen til seksjonen «Krysset ut», og den kommer ikke tilbake i hovedlisten.

Begge kan angres ved å klikke på nytt. Avhukingene lagres slik at de er de samme på PC og mobil. Sammen med avhukingen lagres et øyeblikksbilde av annonsen, så «Søkt» vises selv etter at annonsen er borte fra kilden.

**Krysset ut viser bare aktuelle annonser:** annonser som fortsatt finnes (i jobs-fila eller blant mine egne) og der fristen ikke har gått ut. Nettsiden sletter selv gamle krysset_ut-rader: når fristen har gått ut, eller når annonsen er borte og siste kjøring var vellykket for alle kilder (`meta.alle_kilder_ok`), så en kilde som feiler én natt ikke sletter kryssene. «Søkt»-rader slettes aldri.

## Innlogging

- Siden åpner med en innloggingsskjerm (e-post og passord). Annonselista vises først etter innlogging. Økten huskes i nettleseren.
- «Glemt passord / sett passord» sender en e-post. Lenken i den åpner et skjema for nytt passord (to like felter, minst 8 tegn).
- Øverst til høyre: en rund knapp med initialen «C» som åpner en brukermeny med e-postadressen, «Bytt passord» og «Logg ut». Utlogging gjelder bare nettleseren jeg bruker.
- Registrering av nye brukere er slått av i Supabase.
- Innloggingen beskytter avhukingene og mine egne stillinger. Annonsefilene i docs/ er fortsatt offentlige, siden GitHub Pages ikke har tilgangskontroll.

## Layout

- Rent og ryddig: lys bakgrunn, god luft, én dempet aksentfarge, moderne skrift.
- Toppen: tittelen «Schjolds stillingsradar» (også i fanen, med et radarikon som favicon), «Sist oppdatert» og et byvalg med to knapper: **Oslo** (standard) og **København**. Byen bytter uten at siden lastes på nytt, adressen får #oslo eller #kobenhavn (så bokmerker virker), og siste valg huskes på enheten.
- Over annonsene står en verktøylinje uten overskrift eller antall. Til venstre: «Sorter etter: Frist» (standard) eller «Nyeste først» (etter samme dato som «Lagt ut …»; samme dag sorteres etter frist). Valget huskes på enheten.
- Til høyre på samme linje: «+ Legg til stilling» og et filter med **Alle** (standard), **Deltidsstillinger** og **Internships**. Det gjelder bare de aktuelle annonsene. Valget huskes på enheten og gjelder begge byene. Kategorien settes i scraper/kategori.py: «internship» (også sommerjobb, summer analyst/associate, praktikant og praktikplads) eller «deltid» (studiejobb, student assistant, deltid, vikariat og resten). Hver annonse har nøyaktig én, så «Alle» = «Deltidsstillinger» + «Internships».
- Tre seksjoner: **Aktuelle** (hovedlisten, uten overskrift), **Søkt** og **Krysset ut** (sammenfoldet nederst). Søkt og Krysset ut viser bare annonser fra byen som er valgt.
- Kortene ligger to i bredden på PC og ett på mobil. Kortene i samme rad er like høye. Kilden vises ikke på kortet.
- Alle knapper og kontroller bruker én felles liquid glass-stil (`.glass` i docs/style.css): mørkt glass oppå bildet, klart hvitt glass på lys bakgrunn, samme høyde og hjørner, og ensfarget reserve for nettlesere uten backdrop-filter.
- Fungerer på både PC og mobil.
- Alt på norsk.

## Teknisk løsning

- Nettsiden er en statisk side på GitHub Pages (offentlig repo) som leser annonsene fra én fil per by: docs/jobs_oslo.json og docs/jobs_kobenhavn.json. Avhukingene lagres i en gratis Supabase-database med innlogging, slik at de synkes mellom PC og mobil.
- Supabase-tabell: `job_status(user_id uuid default auth.uid(), job_id text, status text check in ('sokt','krysset_ut'), job jsonb, updated_at timestamptz default now(), primary key (user_id, job_id))`, med RLS for select/insert/update/delete på egne rader. Kolonnen `job` er øyeblikksbildet av annonsen.
- Et Python-skript kjøres av GitHub Actions (.github/workflows/update.yml) omtrent kl. 00:07 og kl. 12:37 norsk tid, for Oslo og København. Det henter, filtrerer og sorterer annonsene og oppdaterer docs/jobs_<by>.json og docs/nye_<by>.json.
  - Cron går i UTC, så det er to linjer per klokkeslett (sommertid og vintertid). Workflowen ser hvilken linje som startet den og slipper bare gjennom den som passer med Oslo-tid.
  - Datafilene som må huskes til neste gang (docs/jobs_*, docs/nye_*, data/forst_sett_*, data/detaljcache.json, data/nav_tilstand.json) committes, og siden publiseres i samme kjøring.
  - Rapporten over forkastede annonser ligger som artefaktene «forkastet_oslo» og «forkastet_kobenhavn» på kjøringen i 14 dager.
  - Et lite oppslag mot Supabase i hver kjøring holder gratisprosjektet i gang.
  - En push som endrer docs/ publiserer siden uten å spørre kildene.
- Adresse: https://christofferschjold.github.io/stillingsradar/. Siden er offentlig, men skjult for søkemotorer med `noindex` (og docs/robots.txt).
- Kontaktopplysninger (e-post og telefon) fjernes fra annonsetekstene før de lagres i cachen, fordi repoet er offentlig.

## København

- **Hva:** studiejobber, internships og praktikplasser i København og omegn, innen de samme fagområdene som Oslo. Arbeidsperiode-regelen gjelder ikke. Faste heltidsstillinger, graduate- og traineeprogrammer er ute.
- **Regler:** config/byer/kobenhavn.yaml har egne danske og engelske ordlister. De erstatter de felles og påvirker ikke Oslo. Danske titler sier ofte bare avdelingen, så tydelige arbeidsoppgaver holder også uten fagord i tittelen (`uten_tittelord`).
- **Kilde: Jobindex** (scraper/sources/jobindex.py). robots.txt tillater ett område og ett søk på opptil to ord, men ikke sidetall. Vi bruker derfor flere smale søk og får maks 20 treff per søk. Bare utdraget fra trefflista brukes.
- **Kilde: The Hub** (scraper/sources/thehub.py), for både København og Oslo. The Hub ga skriftlig tillatelse 17.12.2026 til å hente stillingene via RSS-feeden og API-et. Nettsidene åpnes ikke. Ett RSS-kall per land per kjøring (dk for København, no for Oslo). RSS har ikke sted: det leses fra tittelen, ellers fra teksten. Er det uklart, slås stillingen opp i API-et (søk på selskapet, uten å bla), men bare når den har passert alle de vanlige reglene for byen, og svaret caches. Remote-stillinger tas bare med når byen er nevnt, og bare i den første av byene som nevnes. Uklart sted: ut.
- **Ikke brukt** (sjekket 17.12.2026): Graduateland (er nå JobTeaser, som forbyr automatisk henting), Jobnet (ingen dokumentert API eller vilkår for gjenbruk), CBS CareerGate (krever innlogging) og LinkedIn (forbyr automatisk henting).

Slik er flere byer bygd opp:

| Del | Felles for alle byer | Per by |
| --- | --- | --- |
| Filterregler | config/filters.yaml | config/byer/<by>.yaml (navn, stedsregler, ev. overstyringer) |
| Kilder | – | lista i scraper/byer.py |
| Data | data/detaljcache.json | docs/jobs_<by>.json, data/forst_sett_<by>.json, data/filterlogg_<by>.json (gitignorert) |
| Nettside | docs/app.js, style.css | én oppføring i BYER i docs/app.js |

**Slik legges en ny by til:**

1. Lag config/byer/<by>.yaml med `navn` og `sted`. Andre nøkler fra config/filters.yaml kan legges i samme fil, og erstatter da hele den felles nøkkelen for den byen.
2. Lag kildene i scraper/sources/ (samme datamodell og regler som i CLAUDE.md), og registrer byen i scraper/byer.py.
3. Legg byen til i `BYER` i docs/app.js, og øk `?v=` i docs/index.html.
4. Legg byen til i .github/workflows/update.yml, og kjør testene.

Datoformat og tidssone er de samme (Europe/Oslo og Europe/Copenhagen har samme tid).

## Senere utvidelser (ikke nå)
- Varsler på mobilen.
