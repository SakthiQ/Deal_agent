"""Stay inside a provider's per-minute limits, and know which errors are worth another try.

A free tier limits input tokens per minute as well as requests. Six whole-document calls on a 30-page
agreement pass the request limit easily and break the token one, so both are tracked. The pacer is
shared by every run in the process that uses the same model, because they share the same quota.
"""

from __future__ import annotations

import re
import threading
import time
from collections import deque
from collections.abc import Callable

CHARS_PER_TOKEN = 3.6  # a little low on purpose, so the estimate errs towards waiting
WINDOW_S = 60.0


class Pacer:
    def __init__(
        self,
        min_interval_s: float = 0.0,
        tokens_per_min: int = 0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.min_interval_s, self.tokens_per_min = min_interval_s, tokens_per_min
        self._clock, self._sleep = clock, sleep
        self._sent: deque[list[float]] = deque()  # [time, tokens], oldest first
        self._last = float("-inf")
        self._lock = threading.Lock()

    def _wait_needed(self, tokens: float) -> float:
        now = self._clock()
        while self._sent and now - self._sent[0][0] >= WINDOW_S:
            self._sent.popleft()
        wait = self._last + self.min_interval_s - now
        if self.tokens_per_min:
            used = sum(t for _, t in self._sent)
            for at, t in self._sent:
                if used + tokens <= self.tokens_per_min:
                    break
                used -= t
                wait = max(wait, at + WINDOW_S - now)
        return wait

    def acquire(self, prompt: str) -> list[float]:
        """Block until a call with this prompt fits, and reserve its room. Give the result to `settle`."""
        tokens = len(prompt) / CHARS_PER_TOKEN
        while True:
            with self._lock:
                wait = self._wait_needed(tokens)
                if wait <= 0:
                    self._last = self._clock()
                    slot = [self._last, tokens]
                    self._sent.append(slot)
                    return slot
            self._sleep(wait)

    def settle(self, slot: list[float], actual_tokens: int) -> None:
        if actual_tokens:
            slot[1] = actual_tokens


_PACERS: dict[str, Pacer] = {}
_PACERS_LOCK = threading.Lock()


def shared_pacer(key: str, min_interval_s: float, tokens_per_min: int) -> Pacer:
    with _PACERS_LOCK:
        p = _PACERS.setdefault(key, Pacer())
        p.min_interval_s, p.tokens_per_min = min_interval_s, tokens_per_min
        return p


_NOT_WORTH_RETRYING = re.compile(
    r"PerDay|per day|API key not valid|API_KEY_INVALID|invalid x-api-key|authentication_error|"
    r"PERMISSION_DENIED|Unauthenticated|^\w+: (?:Error code: )?(?:400|401|403|404)\b",
    re.I,
)


def is_retryable(exc: BaseException) -> bool:
    """A wrong key, a malformed request or a spent daily quota fails the same way every time."""
    if type(exc).__name__ == "LLMError":  # an answer that broke the schema: its text says nothing about HTTP
        return True
    return isinstance(exc, Exception) and not _NOT_WORTH_RETRYING.search(f"{type(exc).__name__}: {exc}")


def suggested_wait(exc: BaseException | None) -> float | None:
    """Seconds the provider asked for in a 429, or a full window when it did not say. None if not a 429."""
    text = str(exc)
    if not re.search(r"(?<!\d)429(?!\d)|RESOURCE_EXHAUSTED|rate.?limit", text, re.I):
        return None
    m = re.search(r"retry in ([\d.]+)\s*s|retry_delay\s*\{\s*seconds:\s*(\d+)", text)
    return min(float(m[1] or m[2]) + 1, 90.0) if m else WINDOW_S
