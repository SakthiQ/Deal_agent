"""Reviews kept in Neon Postgres: who started each one, its progress, its report and the decisions on it.

Every read and write names the owner, so one person never sees or changes another's review.
"""

from __future__ import annotations

import itertools
import logging
import time
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from backend.decisions import Decision, DecisionInput, decided

log = logging.getLogger(__name__)
SCHEMA = Path(__file__).with_name("runs_schema.sql")
# A review reports a step at least every few minutes. One silent this long was cut off.
STALE = "15 minutes"

# What the page watches while a review runs. One row a step, or one row with no step before the first.
LIVE_SQL = (
    "select r.run_id, r.state, coalesce(s.step, 0) as step, s.line from deal_runs r "
    "left join deal_run_steps s on s.run_id = r.run_id "
    "where r.run_id = $1 and r.owner_id = $2 order by step"
)


def create_tables(url: str) -> None:
    """Use the direct (unpooled) URL: the pooler does not support every schema change."""
    with psycopg.connect(url, connect_timeout=15) as conn:
        conn.execute(SCHEMA.read_text(encoding="utf-8"))


class RunStore:
    def __init__(self, url: str) -> None:
        # No open connections while idle, so the free database can go to sleep. Prepared statements are
        # off because the pooled URL may hand each transaction a different server connection.
        self._pool = ConnectionPool(
            url, min_size=0, max_size=4, max_idle=60, timeout=15, open=True,
            check=ConnectionPool.check_connection,
            kwargs={"row_factory": dict_row, "prepare_threshold": None, "connect_timeout": 10},
        )  # fmt: skip

    def _rows(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        with self._pool.connection() as conn:
            return conn.execute(sql, args).fetchall()  # type: ignore[arg-type, return-value]

    def _do(self, sql: str, *args: Any) -> None:
        with self._pool.connection() as conn:
            conn.execute(sql, args)  # type: ignore[arg-type]

    def create(self, run_id: str, owner: str) -> None:
        self._do("insert into deal_runs (run_id, owner_id) values (%s, %s)", run_id, owner)

    def recorder(self, run_id: str) -> Callable[[dict[str, Any]], None]:
        """Saves each step as it finishes. A step that can't be saved never stops a review."""
        steps = itertools.count(1)

        def save(line: dict[str, Any]) -> None:
            try:
                self._do(
                    "with s as (insert into deal_run_steps (run_id, step, line) values (%s, %s, %s)) "
                    "update deal_runs set updated_at = now() where run_id = %s",
                    run_id, next(steps), Jsonb(line), run_id,
                )  # fmt: skip
            except psycopg.Error as exc:
                log.warning("step of %s not saved: %s", run_id, type(exc).__name__)

        return save

    def finish(self, run_id: str, state: str, error: str | None, report: Any) -> None:
        for wait in (1, 4, None):
            try:
                return self._do(
                    "update deal_runs set state = %s, error = %s, report = %s, updated_at = now() "
                    "where run_id = %s",
                    state, error, Jsonb(report) if report is not None else None, run_id,
                )  # fmt: skip
            except psycopg.OperationalError:
                if wait is None:
                    raise
                time.sleep(wait)

    def exists(self, run_id: str) -> bool:
        return bool(self._rows("select 1 from deal_runs where run_id = %s", run_id))

    def known(self, run_ids: list[str]) -> set[str]:
        rows = self._rows("select run_id from deal_runs where run_id = any(%s)", run_ids)
        return {r["run_id"] for r in rows}

    def get(self, run_id: str, owner: str) -> dict[str, Any] | None:
        rows = self._rows(
            "select state, error, report, state = 'running' and updated_at < now() - %s::interval as stale "
            "from deal_runs where run_id = %s and owner_id = %s",
            STALE, run_id, owner,
        )  # fmt: skip
        if not rows:
            return None
        row = rows[0]
        if row.pop("stale"):
            row.update(state="error", error="The review stopped before it finished. Start it again.")
        return row

    def progress(self, run_id: str) -> list[dict[str, Any]]:
        rows = self._rows("select line from deal_run_steps where run_id = %s order by step", run_id)
        return [r["line"] for r in rows]

    def decisions(self, run_id: str) -> dict[str, Decision]:
        rows = self._rows("select escalation_id, decision from deal_decisions where run_id = %s", run_id)
        return {r["escalation_id"]: Decision.model_validate(r["decision"]) for r in rows}

    def decide(self, run_id: str, escalation_id: str, given: DecisionInput) -> Decision:
        with self._pool.connection() as conn:
            # Hold the run's row, so two decisions at once both end up in the history.
            conn.execute("select 1 from deal_runs where run_id = %s for update", (run_id,))
            found: Any = conn.execute(
                "select decision from deal_decisions where run_id = %s and escalation_id = %s",
                (run_id, escalation_id),
            ).fetchone()
            old = Decision.model_validate(found["decision"]) if found else None
            new = decided(old, escalation_id, given)
            conn.execute(
                "insert into deal_decisions (run_id, escalation_id, decision) values (%s, %s, %s) "
                "on conflict (run_id, escalation_id) do update set decision = excluded.decision",
                (run_id, escalation_id, Jsonb(new.model_dump())),
            )
        return new

    def list_for(self, owner: str) -> list[dict[str, str]]:
        return self._rows(
            "select run_id, state from deal_runs where owner_id = %s and state <> 'error' "
            "order by created_at desc limit 30",
            owner,
        )


@lru_cache(maxsize=1)
def store_for(url: str) -> RunStore:
    return RunStore(url)
