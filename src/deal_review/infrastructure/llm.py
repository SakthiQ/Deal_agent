"""The one place the model is called (architecture 5.9): retries, timeouts, usage metering.

Agents depend on the `StructuredLLM` protocol, so tests plug in a scripted fake and no test ever
needs a key. Retries on transient errors live here, never in the graph.
"""

from __future__ import annotations

import time
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from deal_review.config import Settings
from deal_review.domain.models import Usage

T = TypeVar("T", bound=BaseModel)


class StructuredLLM(Protocol):
    def invoke(self, prompt: str, schema: type[T], *, purpose: str) -> T: ...


class UsageMeter:
    """Adds up calls, tokens, seconds and (when prices are configured) cost, per purpose."""

    def __init__(self, price_in: float = 0.0, price_out: float = 0.0) -> None:
        self.price_in, self.price_out = price_in, price_out
        self.total = Usage()
        self.by_purpose: dict[str, Usage] = {}

    def add(self, purpose: str, input_tokens: int, output_tokens: int, seconds: float) -> None:
        cost = (input_tokens * self.price_in + output_tokens * self.price_out) / 1_000_000
        for u in (self.total, self.by_purpose.setdefault(purpose, Usage())):
            u.llm_calls += 1
            u.input_tokens += input_tokens
            u.output_tokens += output_tokens
            u.cost_usd = round(u.cost_usd + cost, 6)
            u.seconds = round(u.seconds + seconds, 3)

    @property
    def priced(self) -> bool:
        return self.price_in > 0 or self.price_out > 0


class LLMError(RuntimeError):
    pass


class AnthropicLLM:
    """Structured output from Claude through langchain-anthropic, with metering and retries."""

    def __init__(self, settings: Settings, meter: UsageMeter | None = None, model: str | None = None):
        if settings.anthropic_api_key is None:
            raise LLMError("ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key.")
        self.settings = settings
        self.model = model or settings.main_model
        self.meter = meter or UsageMeter(settings.price_in_per_mtok, settings.price_out_per_mtok)

    def _client(self) -> Any:
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model_name=self.model,
            temperature=self.settings.temperature,
            api_key=self.settings.anthropic_api_key,  # type: ignore[arg-type]
            timeout=self.settings.request_timeout_s,
            max_retries=0,
            stop=None,
            max_tokens_to_sample=8192,
        )

    def invoke(self, prompt: str, schema: type[T], *, purpose: str) -> T:
        @retry(
            retry=retry_if_exception_type(Exception),
            stop=stop_after_attempt(self.settings.max_llm_retries),
            wait=wait_exponential(multiplier=1, min=1, max=20),
            reraise=True,
        )
        def _call() -> T:
            start = time.perf_counter()
            out = self._client().with_structured_output(schema, include_raw=True).invoke(prompt)
            seconds = time.perf_counter() - start
            usage = getattr(out["raw"], "usage_metadata", None) or {}
            self.meter.add(purpose, usage.get("input_tokens", 0), usage.get("output_tokens", 0), seconds)
            if out.get("parsed") is None:
                raise LLMError(f"model output did not match the schema: {out.get('parsing_error')}")
            return out["parsed"]  # type: ignore[no-any-return]

        return _call()
