"""audit_log.jsonl: one line per node execution (PDR FR-13)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.infrastructure.llm import UsageMeter


@dataclass
class AuditLog:
    path: Path | None
    meter: UsageMeter | None = None
    on_line: Callable[[dict[str, Any]], None] | None = None  # also told about each line

    def write(self, **fields: object) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **fields}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, default=str) + "\n")
        if self.on_line:
            self.on_line(json.loads(json.dumps(line, default=str)))

    def snapshot(self) -> tuple[int, int, int]:
        t = self.meter.total if self.meter else None
        return (t.llm_calls, t.input_tokens, t.output_tokens) if t else (0, 0, 0)
