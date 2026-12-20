"""The one place the model is called (architecture 5.9): retries, timeouts, usage metering.

Agents depend on the `StructuredLLM` protocol, so tests plug in a scripted fake and no test ever
needs a key. Retries on transient errors live here, never in the graph.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, SecretStr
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


def _text_of(raw: Any) -> str:
    content = getattr(raw, "content", "")
    if isinstance(content, list):
        return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    return str(content)


def _recover[M: BaseModel](raw: Any, schema: type[M]) -> M | None:
    """Some models answer in a ```json fence instead of the structured channel. Parse that, still strictly."""
    text = _text_of(raw).strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    body = m[1] if m else text
    try:
        return schema.model_validate(json.loads(body))
    except ValueError:  # includes JSON and pydantic validation errors
        return None


class _ChatLLM:
    """Shared call logic: structured output, usage metering, retries. Subclasses build the client."""

    model: str
    meter: UsageMeter
    structured_method: str | None = None  # passed to with_structured_output when set
    min_interval_s: float = 0.0  # spacing between calls, for providers with a requests-per-minute cap
    _last_call: float = 0.0

    def _throttle(self) -> None:
        wait = self._last_call + self.min_interval_s - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    def _client(self) -> Any:
        raise NotImplementedError

    def invoke(self, prompt: str, schema: type[T], *, purpose: str) -> T:
        @retry(
            retry=retry_if_exception_type(Exception),
            stop=stop_after_attempt(self.settings.max_llm_retries),  # type: ignore[attr-defined]
            wait=wait_exponential(multiplier=3, min=6, max=45),
            reraise=True,
        )
        def _call() -> T:
            self._throttle()
            start = time.perf_counter()
            kw: dict[str, Any] = {"method": self.structured_method} if self.structured_method else {}
            out = self._client().with_structured_output(schema, include_raw=True, **kw).invoke(prompt)
            seconds = time.perf_counter() - start
            usage = getattr(out["raw"], "usage_metadata", None) or {}
            self.meter.add(purpose, usage.get("input_tokens", 0), usage.get("output_tokens", 0), seconds)
            if out.get("parsed") is None:
                recovered = _recover(out["raw"], schema)
                if recovered is not None:
                    return recovered
                raw = getattr(out["raw"], "content", "")
                raise LLMError(
                    f"[{purpose}] model output did not match the schema: {out.get('parsing_error')}; "
                    f"raw output began: {str(raw)[:200]!r}"
                )
            return out["parsed"]  # type: ignore[no-any-return]

        return _call()


class AnthropicLLM(_ChatLLM):
    """Claude through langchain-anthropic."""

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
            api_key=self.settings.anthropic_api_key,  # type: ignore[arg-type]
            timeout=self.settings.request_timeout_s,
            max_retries=0,
            stop=None,
            max_tokens_to_sample=8192,
        )


class GeminiLLM(_ChatLLM):
    """Gemini through langchain-google-genai (Google AI Studio key)."""

    def __init__(self, settings: Settings, meter: UsageMeter | None = None, model: str | None = None):
        if settings.google_api_key is None:
            raise LLMError("GOOGLE_API_KEY is not set. Add your Google AI Studio key to .env.")
        self.settings = settings
        self.model = model or settings.gemini_model
        self.min_interval_s = settings.min_call_interval_s  # the free tier allows 15 requests a minute
        self.meter = meter or UsageMeter(settings.price_in_per_mtok, settings.price_out_per_mtok)

    def _client(self) -> Any:
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=self.model,
            google_api_key=self.settings.google_api_key,
            timeout=self.settings.request_timeout_s,
            max_retries=0,
            max_output_tokens=16384,
        )


class OpenAICompatLLM(_ChatLLM):
    """Any OpenAI-compatible endpoint (Groq, OpenRouter) through langchain-openai.

    Tool calling is used for structured output because not every hosted open model supports strict
    JSON-schema mode; the reply is still checked against the same Pydantic schema.
    """

    structured_method = "function_calling"

    def __init__(
        self, settings: Settings, meter: UsageMeter | None, *, name: str, base_url: str,
        key: SecretStr | None, key_name: str, model: str,
    ) -> None:  # fmt: skip
        if key is None:
            raise LLMError(f"{key_name} is not set. Add your {name} key to .env.")
        self.settings, self.model, self.base_url, self.key = settings, model, base_url, key
        self.min_interval_s = settings.min_call_interval_s
        self.meter = meter or UsageMeter(settings.price_in_per_mtok, settings.price_out_per_mtok)

    def _client(self) -> Any:
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=self.model, api_key=self.key, base_url=self.base_url,
            timeout=self.settings.request_timeout_s, max_retries=0, max_completion_tokens=8192,
        )  # fmt: skip


def make_llm(settings: Settings, meter: UsageMeter | None = None) -> StructuredLLM:
    """The model backend chosen by DEAL_PROVIDER."""
    if settings.provider == "gemini":
        return GeminiLLM(settings, meter)
    if settings.provider == "anthropic":
        return AnthropicLLM(settings, meter)
    if settings.provider == "groq":
        return OpenAICompatLLM(
            settings, meter, name="Groq", base_url="https://api.groq.com/openai/v1",
            key=settings.groq_api_key, key_name="GROQ_API_KEY", model=settings.groq_model,
        )  # fmt: skip
    if settings.provider == "openrouter":
        return OpenAICompatLLM(
            settings, meter, name="OpenRouter", base_url="https://openrouter.ai/api/v1",
            key=settings.openrouter_api_key, key_name="OPENROUTER_API_KEY", model=settings.openrouter_model,
        )  # fmt: skip
    raise LLMError(f"unknown DEAL_PROVIDER {settings.provider!r}: use anthropic, gemini, groq or openrouter")
