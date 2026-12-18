# Stillingsradar

Personlig nettside som samler stillingsannonser i Oslo for meg.
Full kravspesifikasjon: SPEC.md. Les den før du gjør endringer.
Profilen min (grunnlaget for filtreringen) står i PROFIL.md. Den er gitignorert og skal aldri committes eller publiseres.

## Teknologi
- Henting: Python 3.12 i scraper/ (requests + BeautifulSoup; Playwright bare for sider som krever JavaScript)
- Filtrering: nøkkelordregler i config/filters.yaml (ingen AI-API)
- Data: docs/jobs_<by>.json (én fil per by, f.eks. jobs_oslo.json), skrevet av skriptet
- Byer: scraper/byer.py (kilder per by), config/byer/<by>.yaml (stedsregler og overstyringer)
- E-postvarsler (LinkedIn og FINN fra Gmail, IMAP, bare lesetilgang): scraper/epost.py, scraper/sources/epostvarsler.py, oppslag hos arbeidsgiver i scraper/arbeidsgiver.py og config/karrieresider.yaml. Hemmelighetene GMAIL_USER og GMAIL_APP_PASSWORD skal aldri skrives til logg, filer eller commits, og e-postinnhold lagres aldri (bare stillingsfelt og hash av Message-ID i data/epostvarsler.json). LinkedIn- og FINN-sidene åpnes aldri.
- Nettside: docs/ (ren HTML, CSS og JavaScript, ingen byggesteg), publisert med GitHub Pages
- Avhukinger: Supabase (tabellen job_status), innlogging med e-post og passord (påkrevd for å se siden; passordet setter jeg selv)
- Tidsstyring: GitHub Actions, .github/workflows/update.yml (kl. 00:07 og 12:37 norsk tid, og manuelt med `gh workflow run update.yml`; uten en kilde: `-f hopp_over=jobindex`)
- Nettadresse: https://christofferschjold.github.io/stillingsradar/ (repo: christofferschjold/stillingsradar, offentlig)

## Arbeidsregler
- Jeg lærer Python: forklar kort hva koden gjør og hvorfor, og skriv kommentarer på norsk.
- Bygg og test én kilde om gangen. Kjør koden og vis meg resultatet før du går videre.
- Én scraper per kilde i scraper/sources/. Alle returnerer samme datamodell.
- Vær høflig mot kildene: tydelig User-Agent, pause mellom forespørsler, maks to kjøringer i døgnet.
- Supabase: bare den offentlige nøkkelen (anon/publishable) i docs/. Aldri service_role- eller secret-nøkkelen.
- Repoet er offentlig: aldri commit personopplysninger. Cachen maskerer e-poster og telefonnumre (masker_kontakt i scraper/tekst.py). Nye testfiler i tests/fixtures/ må renses for kontaktpersoner før commit.
- Edge Function-en supabase/functions/hent-annonse («Hent» i «+ Legg til stilling») får reglene fra regler.js. Etter endringer i config/ eller mønstrene i scraper/: kjør `python -m scraper.lag_regler_js` og legg ut funksjonen på nytt (se supabase/README.md).
- Workflowen committer data til main to ganger i døgnet: kjør `git pull --rebase` før du begynner og før du pusher.
- Push som endrer docs/ publiserer siden med en gang. Øk `?v=` i docs/index.html når CSS eller JS endres.
- Design: Alle knapper og kontroller bruker den felles liquid glass-stilen. Nye funksjoner skal følge den. (Klassene `glass` og `glass-lys` i docs/style.css; forklaringen står over `.glass`.)
- Ikke endre ordlistene i config/filters.yaml uten å spørre meg først.
- All tekst på nettsiden på norsk. Datoformat: «21. desember 2026, kl. 12:00».
- Tidssone: Europe/Oslo overalt.
- Jeg bruker Windows og PowerShell.

## Datamodell for én annonse
id, tittel, selskap, stillingstype, kategori («internship» eller «deltid»), omrade, sted, oppstart,
frist (ISO 8601 eller null), lopende_frist (true/false), kilde, url,
forst_sett (ISO 8601), publisert (kildens dato «2026-11-21» eller null),
sjekk_krav (true/false), sjekk_krav_forklaring (liste med lesbare grunner), relevans (tall),
detaljer_url, detaljer_kilde (e-postvarsler: hvor frist og beskrivelse ble funnet, ellers null),
sjekk_frist (true når fristen til en e-poststilling ikke ble funnet)

docs/jobs_<by>.json: { sist_oppdatert, meta: { alle_kilder_ok, kilder }, annonser: [...] }
docs/nye_<by>.json: bare annonsene som er nye i siste kjøring (forst_sett lik generert), med forst_sett og kort_beskrivelse (til varselet etter hver oppdatering).
docs/nye_<by>_24t.json: samme format, men alle annonser sett første gang siste 24 timer (begge kjøringene), nyeste først.
kort_beskrivelse lages i scraper/beskrivelse.py: maks 300 tegn, og aldri navn, e-post eller telefonnummer.
Stillinger jeg legger til selv ligger i Supabase-tabellen manuelle_jobber, ikke i jobs-fila.
