-- ════════════════════════════════════════════════════════════════════════════
--  Obsidia — Production Schema for Supabase
--  Run this in: Supabase Dashboard → SQL Editor → New query → Paste → Run
--
--  MIGRATION-SAFE: idempotent. Safe to run on a fresh project OR over an
--  existing partial schema — uses ADD COLUMN IF NOT EXISTS for every field
--  so older tables get upgraded in place. Drops nothing.
--
--  Tested against: PostgreSQL 15 (Supabase default)
-- ════════════════════════════════════════════════════════════════════════════

-- ── 0. Extensions ────────────────────────────────────────────────────────
create extension if not exists "uuid-ossp";
create extension if not exists "pgcrypto";

-- ── Helper: updated_at trigger function ──────────────────────────────────
create or replace function public.set_updated_at()
returns trigger language plpgsql as $$
begin
  new.updated_at = now();
  return new;
end; $$;

-- ════════════════════════════════════════════════════════════════════════════
--  1. PROFILES — extends auth.users with app-level fields
-- ════════════════════════════════════════════════════════════════════════════

-- Pre-migration: handle older profiles schemas where PK was named "id" instead
-- of "user_id" (common Supabase tutorial pattern). Rename in place if needed.
do $$
begin
  if exists (
    select 1 from information_schema.tables
    where table_schema = 'public' and table_name = 'profiles'
  ) then
    if exists (
      select 1 from information_schema.columns
      where table_schema = 'public' and table_name = 'profiles' and column_name = 'id'
    ) and not exists (
      select 1 from information_schema.columns
      where table_schema = 'public' and table_name = 'profiles' and column_name = 'user_id'
    ) then
      alter table public.profiles rename column id to user_id;
      raise notice 'Renamed profiles.id → profiles.user_id';
    end if;
  end if;
end $$;

create table if not exists public.profiles (
  user_id           uuid primary key references auth.users(id) on delete cascade,
  created_at        timestamptz not null default now()
);

-- Make sure user_id exists (covers case where table existed with different PK name)
alter table public.profiles add column if not exists user_id uuid;
do $$ begin
  alter table public.profiles
    add constraint profiles_user_id_fkey
    foreign key (user_id) references auth.users(id) on delete cascade;
exception when duplicate_object then null; end $$;

-- Migration-safe column additions
alter table public.profiles add column if not exists handle             text;
alter table public.profiles add column if not exists display_name       text;
alter table public.profiles add column if not exists avatar_url         text;
alter table public.profiles add column if not exists plan               text not null default 'Free';
alter table public.profiles add column if not exists stripe_customer_id text;
alter table public.profiles add column if not exists tg_chat_id         text;
alter table public.profiles add column if not exists discord_webhook    text;
alter table public.profiles add column if not exists email_alerts       boolean not null default true;
alter table public.profiles add column if not exists verified           boolean not null default false;
alter table public.profiles add column if not exists updated_at         timestamptz not null default now();

-- Constraints (added with IF NOT EXISTS pattern)
do $$ begin
  alter table public.profiles add constraint profiles_handle_unique unique (handle);
exception when duplicate_object then null; when duplicate_table then null; end $$;

do $$ begin
  alter table public.profiles add constraint profiles_plan_check
    check (plan in ('Free','Pro','Trader','Quant'));
exception when duplicate_object then null; end $$;

create index if not exists profiles_handle_idx on public.profiles (handle);
create index if not exists profiles_plan_idx on public.profiles (plan);

drop trigger if exists profiles_updated_at on public.profiles;
create trigger profiles_updated_at
  before update on public.profiles
  for each row execute function public.set_updated_at();

-- Auto-create profile row on user signup
create or replace function public.handle_new_user()
returns trigger language plpgsql security definer as $$
begin
  insert into public.profiles (user_id, display_name, avatar_url)
  values (
    new.id,
    coalesce(new.raw_user_meta_data->>'full_name', new.raw_user_meta_data->>'name'),
    new.raw_user_meta_data->>'avatar_url'
  )
  on conflict (user_id) do nothing;
  return new;
end; $$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

alter table public.profiles enable row level security;

drop policy if exists "profiles read self or public" on public.profiles;
create policy "profiles read self or public"
  on public.profiles for select using (true);

drop policy if exists "profiles update self" on public.profiles;
create policy "profiles update self"
  on public.profiles for update using (user_id = auth.uid());


-- ════════════════════════════════════════════════════════════════════════════
--  2. WAITLIST
-- ════════════════════════════════════════════════════════════════════════════

create table if not exists public.waitlist (
  id          uuid primary key default gen_random_uuid(),
  email       text not null unique,
  created_at  timestamptz not null default now()
);

alter table public.waitlist add column if not exists source       text default 'landing';
alter table public.waitlist add column if not exists ip_addr      inet;
alter table public.waitlist add column if not exists user_agent   text;
alter table public.waitlist add column if not exists contacted_at timestamptz;

create index if not exists waitlist_created_at_idx
  on public.waitlist (created_at desc);

alter table public.waitlist enable row level security;

drop policy if exists "waitlist anon insert" on public.waitlist;
create policy "waitlist anon insert"
  on public.waitlist for insert with check (true);

drop policy if exists "waitlist self read" on public.waitlist;
create policy "waitlist self read"
  on public.waitlist for select using (auth.uid() is not null);


-- ════════════════════════════════════════════════════════════════════════════
--  3. STRATEGIES
-- ════════════════════════════════════════════════════════════════════════════

create table if not exists public.strategies (
  id         uuid primary key default gen_random_uuid(),
  user_id    uuid not null references auth.users(id) on delete cascade,
  name       text not null,
  symbol     text not null,
  timeframe  text not null,
  dsl_json   jsonb not null,
  created_at timestamptz not null default now()
);

-- Migration-safe column additions for existing rows
alter table public.strategies add column if not exists status            text not null default 'draft';
alter table public.strategies add column if not exists description       text;
alter table public.strategies add column if not exists is_public         boolean not null default false;
alter table public.strategies add column if not exists is_verified       boolean not null default false;
alter table public.strategies add column if not exists price_usd_monthly numeric(10,2);
alter table public.strategies add column if not exists return_pct        numeric(8,3);
alter table public.strategies add column if not exists win_rate          numeric(5,2);
alter table public.strategies add column if not exists sharpe            numeric(6,3);
alter table public.strategies add column if not exists max_drawdown_pct  numeric(6,2);
alter table public.strategies add column if not exists trade_count       integer default 0;
alter table public.strategies add column if not exists last_fired_at     timestamptz;
alter table public.strategies add column if not exists last_backtest_at  timestamptz;
alter table public.strategies add column if not exists updated_at        timestamptz not null default now();

-- Constraints
do $$ begin
  alter table public.strategies add constraint strategies_timeframe_check
    check (timeframe in ('1m','5m','15m','1h','4h','1d'));
exception when duplicate_object then null; end $$;

do $$ begin
  alter table public.strategies add constraint strategies_status_check
    check (status in ('draft','live','paused'));
exception when duplicate_object then null; end $$;

-- Indexes (created AFTER columns are guaranteed to exist)
create index if not exists strategies_user_idx
  on public.strategies (user_id, created_at desc);
create index if not exists strategies_public_idx
  on public.strategies (is_public, status, return_pct desc)
  where is_public = true;
create index if not exists strategies_status_idx
  on public.strategies (status)
  where status = 'live';
create index if not exists strategies_symbol_idx on public.strategies (symbol);

drop trigger if exists strategies_updated_at on public.strategies;
create trigger strategies_updated_at
  before update on public.strategies
  for each row execute function public.set_updated_at();

alter table public.strategies enable row level security;

drop policy if exists "strategies own all" on public.strategies;
create policy "strategies own all"
  on public.strategies for all
  using (user_id = auth.uid())
  with check (user_id = auth.uid());

drop policy if exists "strategies public read" on public.strategies;
create policy "strategies public read"
  on public.strategies for select
  using (is_public = true);


-- ════════════════════════════════════════════════════════════════════════════
--  4. BACKTESTS
-- ════════════════════════════════════════════════════════════════════════════

create table if not exists public.backtests (
  id          uuid primary key default gen_random_uuid(),
  strategy_id uuid not null references public.strategies(id) on delete cascade,
  params_json jsonb not null,
  result_json jsonb not null,
  ran_at      timestamptz not null default now()
);

-- Migration-safe: add user_id if missing, backfill from strategies, enforce NOT NULL
alter table public.backtests add column if not exists user_id uuid;

update public.backtests b
set user_id = s.user_id
from public.strategies s
where b.strategy_id = s.id and b.user_id is null;

do $$ begin
  alter table public.backtests
    add constraint backtests_user_id_fkey
    foreign key (user_id) references auth.users(id) on delete cascade;
exception when duplicate_object then null; end $$;

do $$ begin
  if not exists (select 1 from public.backtests where user_id is null) then
    alter table public.backtests alter column user_id set not null;
  end if;
end $$;

alter table public.backtests add column if not exists return_pct       numeric(8,3);
alter table public.backtests add column if not exists win_rate         numeric(5,2);
alter table public.backtests add column if not exists sharpe           numeric(6,3);
alter table public.backtests add column if not exists max_drawdown_pct numeric(6,2);
alter table public.backtests add column if not exists trade_count      integer;

create index if not exists backtests_strategy_idx
  on public.backtests (strategy_id, ran_at desc);
create index if not exists backtests_user_idx
  on public.backtests (user_id, ran_at desc);

alter table public.backtests enable row level security;

drop policy if exists "backtests own read" on public.backtests;
create policy "backtests own read"
  on public.backtests for select using (user_id = auth.uid());

drop policy if exists "backtests own insert" on public.backtests;
create policy "backtests own insert"
  on public.backtests for insert with check (user_id = auth.uid());


-- ════════════════════════════════════════════════════════════════════════════
--  5. ALERTS
-- ════════════════════════════════════════════════════════════════════════════

create table if not exists public.alerts (
  id          uuid primary key default gen_random_uuid(),
  strategy_id uuid not null references public.strategies(id) on delete cascade,
  symbol      text not null,
  side        text not null,
  fired_at    timestamptz not null default now(),
  price       numeric(20,8) not null
);

-- Migration-safe: add user_id if missing, backfill from strategies, then enforce NOT NULL
alter table public.alerts add column if not exists user_id    uuid;
alter table public.alerts add column if not exists created_at timestamptz not null default now();

update public.alerts a
set user_id = s.user_id
from public.strategies s
where a.strategy_id = s.id and a.user_id is null;

do $$ begin
  alter table public.alerts
    add constraint alerts_user_id_fkey
    foreign key (user_id) references auth.users(id) on delete cascade;
exception when duplicate_object then null; end $$;

do $$ begin
  if not exists (select 1 from public.alerts where user_id is null) then
    alter table public.alerts alter column user_id set not null;
  end if;
end $$;

alter table public.alerts add column if not exists suggested_entry    numeric(20,8);
alter table public.alerts add column if not exists suggested_sl       numeric(20,8);
alter table public.alerts add column if not exists suggested_tp       numeric(20,8);
alter table public.alerts add column if not exists ai_summary         text;
alter table public.alerts add column if not exists ai_confidence      smallint;
alter table public.alerts add column if not exists read               boolean not null default false;
alter table public.alerts add column if not exists delivered_channels text[] default '{}';

do $$ begin
  alter table public.alerts add constraint alerts_side_check
    check (side in ('long','short'));
exception when duplicate_object then null; end $$;

do $$ begin
  alter table public.alerts add constraint alerts_confidence_check
    check (ai_confidence is null or ai_confidence between 0 and 10);
exception when duplicate_object then null; end $$;

create index if not exists alerts_user_idx
  on public.alerts (user_id, fired_at desc);
create index if not exists alerts_strategy_idx
  on public.alerts (strategy_id, fired_at desc);
create index if not exists alerts_unread_idx
  on public.alerts (user_id, fired_at desc) where read = false;
create index if not exists alerts_symbol_idx on public.alerts (symbol);

alter table public.alerts enable row level security;

drop policy if exists "alerts own all" on public.alerts;
create policy "alerts own all"
  on public.alerts for all
  using (user_id = auth.uid())
  with check (user_id = auth.uid());


-- ════════════════════════════════════════════════════════════════════════════
--  6. TRADES_PAPER
-- ════════════════════════════════════════════════════════════════════════════

create table if not exists public.trades_paper (
  id           uuid primary key default gen_random_uuid(),
  strategy_id  uuid references public.strategies(id) on delete set null,
  symbol       text not null,
  side         text not null,
  entry_price  numeric(20,8) not null,
  qty          numeric(20,8) not null,
  notional_usd numeric(20,2) not null,
  opened_at    timestamptz not null default now(),
  created_at   timestamptz not null default now()
);

-- Migration-safe: add user_id if missing
alter table public.trades_paper add column if not exists user_id uuid;

update public.trades_paper t
set user_id = s.user_id
from public.strategies s
where t.strategy_id = s.id and t.user_id is null;

do $$ begin
  alter table public.trades_paper
    add constraint trades_user_id_fkey
    foreign key (user_id) references auth.users(id) on delete cascade;
exception when duplicate_object then null; end $$;

do $$ begin
  if not exists (select 1 from public.trades_paper where user_id is null) then
    alter table public.trades_paper alter column user_id set not null;
  end if;
end $$;

alter table public.trades_paper add column if not exists alert_id    uuid references public.alerts(id) on delete set null;
alter table public.trades_paper add column if not exists exit_price  numeric(20,8);
alter table public.trades_paper add column if not exists pnl_usd     numeric(20,2);
alter table public.trades_paper add column if not exists pnl_pct     numeric(10,4);
alter table public.trades_paper add column if not exists exit_reason text;
alter table public.trades_paper add column if not exists is_live     boolean not null default false;
alter table public.trades_paper add column if not exists closed_at   timestamptz;

do $$ begin
  alter table public.trades_paper add constraint trades_side_check
    check (side in ('long','short'));
exception when duplicate_object then null; end $$;

do $$ begin
  alter table public.trades_paper add constraint trades_exit_reason_check
    check (exit_reason is null or exit_reason in ('tp','sl','time','manual'));
exception when duplicate_object then null; end $$;

create index if not exists trades_user_idx
  on public.trades_paper (user_id, opened_at desc);
create index if not exists trades_strategy_idx
  on public.trades_paper (strategy_id, opened_at desc);
create index if not exists trades_open_idx
  on public.trades_paper (user_id) where closed_at is null;

alter table public.trades_paper enable row level security;

drop policy if exists "trades own all" on public.trades_paper;
create policy "trades own all"
  on public.trades_paper for all
  using (user_id = auth.uid())
  with check (user_id = auth.uid());


-- ════════════════════════════════════════════════════════════════════════════
--  7. SUBSCRIPTIONS
-- ════════════════════════════════════════════════════════════════════════════

create table if not exists public.subscriptions (
  id                uuid primary key default gen_random_uuid(),
  subscriber_id     uuid not null references auth.users(id) on delete cascade,
  strategy_id       uuid not null references public.strategies(id) on delete cascade,
  price_usd_monthly numeric(10,2) not null,
  started_at        timestamptz not null default now()
);

alter table public.subscriptions add column if not exists status                 text not null default 'active';
alter table public.subscriptions add column if not exists stripe_subscription_id text;
alter table public.subscriptions add column if not exists cancelled_at           timestamptz;

do $$ begin
  alter table public.subscriptions add constraint subscriptions_status_check
    check (status in ('active','cancelled','past_due'));
exception when duplicate_object then null; end $$;

do $$ begin
  alter table public.subscriptions add constraint subs_subscriber_strategy_unique
    unique (subscriber_id, strategy_id);
exception when duplicate_object then null; when duplicate_table then null; end $$;

create index if not exists subscriptions_subscriber_idx
  on public.subscriptions (subscriber_id, status);
create index if not exists subscriptions_strategy_idx
  on public.subscriptions (strategy_id, status);

alter table public.subscriptions enable row level security;

drop policy if exists "subs own read" on public.subscriptions;
create policy "subs own read"
  on public.subscriptions for select
  using (
    subscriber_id = auth.uid()
    or exists (
      select 1 from public.strategies s
      where s.id = strategy_id and s.user_id = auth.uid()
    )
  );

drop policy if exists "subs subscriber insert" on public.subscriptions;
create policy "subs subscriber insert"
  on public.subscriptions for insert with check (subscriber_id = auth.uid());


-- ════════════════════════════════════════════════════════════════════════════
--  8. AI_BRIEFS
-- ════════════════════════════════════════════════════════════════════════════

create table if not exists public.ai_briefs (
  id           uuid primary key default gen_random_uuid(),
  alert_id     uuid not null references public.alerts(id) on delete cascade,
  brief_text   text not null,
  generated_at timestamptz not null default now()
);

alter table public.ai_briefs add column if not exists confidence smallint;
alter table public.ai_briefs add column if not exists model_used text;
alter table public.ai_briefs add column if not exists cost_usd   numeric(10,6);

do $$ begin
  alter table public.ai_briefs add constraint ai_briefs_confidence_check
    check (confidence is null or confidence between 0 and 10);
exception when duplicate_object then null; end $$;

create index if not exists ai_briefs_alert_idx on public.ai_briefs (alert_id);

alter table public.ai_briefs enable row level security;

drop policy if exists "ai briefs read via alert" on public.ai_briefs;
create policy "ai briefs read via alert"
  on public.ai_briefs for select
  using (
    exists (
      select 1 from public.alerts a
      where a.id = alert_id and a.user_id = auth.uid()
    )
  );


-- ════════════════════════════════════════════════════════════════════════════
--  9. NOTIFICATIONS
-- ════════════════════════════════════════════════════════════════════════════

create table if not exists public.notifications (
  id         uuid primary key default gen_random_uuid(),
  kind       text not null,
  title      text not null,
  created_at timestamptz not null default now()
);

-- Migration-safe: add user_id if missing
alter table public.notifications add column if not exists user_id uuid;

do $$ begin
  alter table public.notifications
    add constraint notifications_user_id_fkey
    foreign key (user_id) references auth.users(id) on delete cascade;
exception when duplicate_object then null; end $$;

do $$ begin
  if not exists (select 1 from public.notifications where user_id is null) then
    alter table public.notifications alter column user_id set not null;
  end if;
end $$;

alter table public.notifications add column if not exists body text;
alter table public.notifications add column if not exists link text;
alter table public.notifications add column if not exists read boolean not null default false;

create index if not exists notifications_user_idx
  on public.notifications (user_id, created_at desc);
create index if not exists notifications_unread_idx
  on public.notifications (user_id, created_at desc) where read = false;

alter table public.notifications enable row level security;

drop policy if exists "notifications own all" on public.notifications;
create policy "notifications own all"
  on public.notifications for all
  using (user_id = auth.uid())
  with check (user_id = auth.uid());


-- ════════════════════════════════════════════════════════════════════════════
-- 10. SR_ZONES
-- ════════════════════════════════════════════════════════════════════════════

create table if not exists public.sr_zones (
  id           uuid primary key default gen_random_uuid(),
  symbol       text not null,
  timeframe    text not null,
  kind         text not null,
  center       numeric(20,8) not null,
  low          numeric(20,8) not null,
  high         numeric(20,8) not null,
  computed_at  timestamptz not null default now()
);

alter table public.sr_zones add column if not exists touches       integer not null default 1;
alter table public.sr_zones add column if not exists score         numeric(10,3);
alter table public.sr_zones add column if not exists last_touch_at timestamptz;

do $$ begin
  alter table public.sr_zones add constraint sr_zones_kind_check
    check (kind in ('support','resistance'));
exception when duplicate_object then null; end $$;

create index if not exists sr_zones_lookup_idx
  on public.sr_zones (symbol, timeframe, score desc);
create index if not exists sr_zones_recent_idx
  on public.sr_zones (computed_at desc);

alter table public.sr_zones enable row level security;

drop policy if exists "sr public read" on public.sr_zones;
create policy "sr public read"
  on public.sr_zones for select using (true);


-- ════════════════════════════════════════════════════════════════════════════
-- 11. OHLCV_META
-- ════════════════════════════════════════════════════════════════════════════

create table if not exists public.ohlcv_meta (
  symbol         text not null,
  timeframe      text not null,
  first_bar_at   timestamptz not null,
  last_bar_at    timestamptz not null,
  bar_count      bigint not null,
  last_synced_at timestamptz not null default now(),
  primary key (symbol, timeframe)
);

alter table public.ohlcv_meta enable row level security;

drop policy if exists "ohlcv meta public read" on public.ohlcv_meta;
create policy "ohlcv meta public read"
  on public.ohlcv_meta for select using (true);


-- ════════════════════════════════════════════════════════════════════════════
-- 12. LEADERBOARD VIEW — strategies ranked by performance
-- ════════════════════════════════════════════════════════════════════════════

create or replace view public.leaderboard_strategies
with (security_invoker = on)
as
select
  s.id              as strategy_id,
  s.name            as strategy_name,
  s.symbol,
  s.timeframe,
  coalesce(p.handle, p.display_name, 'unknown') as creator,
  p.avatar_url      as creator_avatar,
  p.verified        as creator_verified,
  s.is_verified     as strategy_verified,
  s.return_pct      as return_pct_30d,
  s.win_rate,
  s.sharpe,
  s.max_drawdown_pct,
  s.trade_count,
  coalesce(sub.subscriber_count, 0) as subscribers,
  s.price_usd_monthly,
  s.last_fired_at,
  s.created_at
from public.strategies s
join public.profiles p on p.user_id = s.user_id
left join (
  select strategy_id, count(*)::int as subscriber_count
  from public.subscriptions
  where status = 'active'
  group by strategy_id
) sub on sub.strategy_id = s.id
where s.is_public = true and s.status = 'live'
order by s.return_pct desc nulls last;


-- ════════════════════════════════════════════════════════════════════════════
-- 13. CREATOR LEADERBOARD VIEW
-- ════════════════════════════════════════════════════════════════════════════

create or replace view public.leaderboard_creators
with (security_invoker = on)
as
select
  p.user_id,
  p.handle,
  p.display_name,
  p.avatar_url,
  p.verified,
  count(s.id)::int                         as strategies_count,
  avg(s.return_pct)::numeric(8,3)          as avg_return_30d,
  coalesce(sum(sub.subscriber_count), 0)::int as total_subscribers,
  coalesce(sum(sub.subscriber_count * s.price_usd_monthly), 0)::numeric(12,2)
                                            as estimated_monthly_revenue
from public.profiles p
join public.strategies s on s.user_id = p.user_id and s.is_public and s.status = 'live'
left join (
  select strategy_id, count(*)::int as subscriber_count
  from public.subscriptions where status = 'active'
  group by strategy_id
) sub on sub.strategy_id = s.id
group by p.user_id, p.handle, p.display_name, p.avatar_url, p.verified
having count(s.id) > 0
order by avg(s.return_pct) desc nulls last;


-- ════════════════════════════════════════════════════════════════════════════
-- 14. DASHBOARD KPI VIEW — single-row summary per user
-- ════════════════════════════════════════════════════════════════════════════

create or replace view public.user_kpis
with (security_invoker = on)
as
select
  u.id as user_id,
  (select count(*) from public.strategies where user_id = u.id)::int
    as total_strategies,
  (select count(*) from public.strategies where user_id = u.id and status = 'live')::int
    as live_strategies,
  (select count(*) from public.alerts
     where user_id = u.id and fired_at > now() - interval '24 hours')::int
    as active_alerts_24h,
  coalesce((select sum(pnl_usd) from public.trades_paper
     where user_id = u.id and opened_at > now() - interval '30 days'), 0)::numeric(20,2)
    as paper_pnl_30d,
  (select count(*) from public.notifications where user_id = u.id and read = false)::int
    as unread_notifications
from auth.users u;


-- ════════════════════════════════════════════════════════════════════════════
-- 15. BACKFILL — auto-create profiles for any auth.users that don't have one
--                (covers the case where users existed before this trigger)
-- ════════════════════════════════════════════════════════════════════════════

insert into public.profiles (user_id, display_name, avatar_url)
select
  u.id,
  coalesce(u.raw_user_meta_data->>'full_name', u.raw_user_meta_data->>'name'),
  u.raw_user_meta_data->>'avatar_url'
from auth.users u
on conflict (user_id) do nothing;


-- ════════════════════════════════════════════════════════════════════════════
-- 16. DONE — verification queries (uncomment to run)
-- ════════════════════════════════════════════════════════════════════════════
-- select schemaname, tablename from pg_tables where schemaname = 'public' order by tablename;
-- select schemaname, viewname  from pg_views  where schemaname = 'public' order by viewname;
-- select tablename, rowsecurity from pg_tables where schemaname = 'public';
-- select column_name, data_type from information_schema.columns
--   where table_schema = 'public' and table_name = 'strategies' order by ordinal_position;
