-- Stillingsradar: tre nye felt i manuelle_jobber, som «Hent» fyller ut.
-- Kjøres én gang i Supabase: SQL Editor -> New query -> lim inn -> Run.
-- Trygt å kjøre flere ganger. Stillingene du har lagt til fra før, beholdes.

alter table public.manuelle_jobber
  add column if not exists omrade text,
  add column if not exists kategori text check (kategori in ('internship', 'deltid')),
  add column if not exists kort_beskrivelse text check (char_length(kort_beskrivelse) <= 300);

-- Gjør at nettsiden ser de nye feltene med en gang.
notify pgrst, 'reload schema';
