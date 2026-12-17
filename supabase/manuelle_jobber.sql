-- Stillingsradar: stillinger jeg legger til selv (f.eks. fra FINN, som ikke skal scrapes).
-- Kjøres én gang i Supabase: SQL Editor -> New query -> lim inn -> Run.

create table public.manuelle_jobber (
  id            uuid primary key default gen_random_uuid(),
  user_id       uuid not null default auth.uid(),
  by            text not null default 'oslo',          -- hvilken by stillingen vises under
  tittel        text not null check (char_length(tittel) between 1 and 300),
  selskap       text,
  url           text check (url is null or url ~* '^https?://'),
  stillingstype text,
  frist         date,                                  -- null når fristen er løpende
  lopende_frist boolean not null default false,
  sted          text default 'Oslo',
  oppstart      text,
  omrade        text,
  kategori      text check (kategori in ('internship', 'deltid')),
  kort_beskrivelse text check (char_length(kort_beskrivelse) <= 300),
  opprettet     timestamptz not null default now()    -- vises som «Lagt ut …»
);

-- Row Level Security: samme oppsett som job_status – bare egne rader.
alter table public.manuelle_jobber enable row level security;

create policy "Se egne stillinger" on public.manuelle_jobber
  for select to authenticated
  using ((select auth.uid()) = user_id);

create policy "Legge til egne stillinger" on public.manuelle_jobber
  for insert to authenticated
  with check ((select auth.uid()) = user_id);

create policy "Endre egne stillinger" on public.manuelle_jobber
  for update to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

create policy "Slette egne stillinger" on public.manuelle_jobber
  for delete to authenticated
  using ((select auth.uid()) = user_id);
