# Supabase

| Fil | Hva den gjør |
|---|---|
| `oppsett.sql` | Tabellen for avhukinger (kjørt) |
| `manuelle_jobber.sql` | Tabellen for stillinger du legger til selv (kjørt) |
| `manuelle_jobber_nye_felt.sql` | Legger til område, kategori og kort beskrivelse i tabellen |
| `functions/hent-annonse/` | Edge Function-en bak knappen «Hent» |

## Legge ut «hent-annonse»

Trenger [Supabase CLI](https://github.com/supabase/cli/releases) (`supabase.exe`, uten Node) eller Node med `npx supabase`.
Kjør i PowerShell fra prosjektmappa:

```powershell
supabase login          # én gang per PC, åpner nettleseren
python -m scraper.lag_regler_js
supabase functions deploy hent-annonse --use-api --remote=spmfbqwvuztsmnzkcupd
```

`--use-api` betyr at Supabase pakker funksjonen selv, så du trenger ikke Docker.
Innloggingen lagres på PC-en din. Den skal aldri inn i repoet.
