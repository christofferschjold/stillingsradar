-- Stillingsradar: tabell for avhukinger (✓ søkt / ✗ krysset ut).
-- Kjøres én gang i Supabase: SQL Editor -> New query -> lim inn -> Run.

create table public.job_status (
  user_id    uuid default auth.uid(),
  job_id     text,
  status     text check (status in ('sokt', 'krysset_ut')),
  job        jsonb,                         -- øyeblikksbilde av annonsen (vises selv om den forsvinner)
  updated_at timestamptz default now(),
  primary key (user_id, job_id)
);

-- Row Level Security: hver innlogget bruker ser og endrer bare sine egne rader.
-- Uten innlogging (bare den offentlige nøkkelen) gir tabellen ingen rader.
alter table public.job_status enable row level security;

create policy "Se egne avhukinger" on public.job_status
  for select to authenticated
  using ((select auth.uid()) = user_id);

create policy "Legge til egne avhukinger" on public.job_status
  for insert to authenticated
  with check ((select auth.uid()) = user_id);

create policy "Endre egne avhukinger" on public.job_status
  for update to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

create policy "Slette egne avhukinger" on public.job_status
  for delete to authenticated
  using ((select auth.uid()) = user_id);
