-- Tables for reviews kept in Neon Postgres. Safe to run again: uv run deal-review db-setup
create table if not exists deal_runs (
    run_id     text primary key,
    owner_id   text not null,                 -- the Neon Auth user who started it
    state      text not null default 'running' check (state in ('running', 'done', 'error')),
    error      text,
    report     jsonb,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create index if not exists deal_runs_owner on deal_runs (owner_id, created_at desc);

create table if not exists deal_run_steps (
    run_id text not null references deal_runs on delete cascade,
    step   integer not null,
    line   jsonb not null,                    -- one line of audit_log.jsonl
    primary key (run_id, step)
);

create table if not exists deal_decisions (
    run_id        text not null references deal_runs on delete cascade,
    escalation_id text not null,
    decision      jsonb not null,
    primary key (run_id, escalation_id)
);
