"""Seal a live query, so a browser can watch one review and nothing else.

Neon publishes only a TypeScript kit for sealing, and says the format underneath may change, so this runs
that kit in Node rather than copying the format. Without Node the page checks for progress every few seconds.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Any
from urllib.parse import urlsplit

from backend.config import PROJECT_DIR

SEALER = PROJECT_DIR / "frontend" / "scripts" / "seal-query.mjs"


class LiveUnavailable(Exception):
    pass


def seal(sql: str, params: list[str], secret: str, database_url: str) -> dict[str, Any]:
    node = shutil.which("node")
    if not node or not SEALER.exists():
        raise LiveUnavailable("Node or the sealing script is missing")
    db = urlsplit(database_url).path.lstrip("/")
    try:
        done = subprocess.run(
            [node, str(SEALER)], input=json.dumps({"db": db, "sql": sql, "params": params}),
            env={**os.environ, "NEON_REALTIME_SECRET": secret},  # never on the command line, where it shows
            capture_output=True, text=True, encoding="utf-8", timeout=15, check=True,
        )  # fmt: skip
        return json.loads(done.stdout)
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        raise LiveUnavailable(type(exc).__name__) from exc
