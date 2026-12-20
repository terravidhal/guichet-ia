"""Resilient OpenAI-compatible chat client for the live LLM mode.

Handles reasoning models (strip reasoning, enforce a minimum completion
budget so ``content`` is not empty), retries on 429/5xx/timeouts with
exponential backoff and jitter, a fallback provider that inherits the primary
base URL and API key when left empty, and daily quotas shared through Redis.
All tests inject a fake transport; no real key or network call is required.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, cast

import httpx
from redis.asyncio import Redis

from app.core.config import Settings
from app.core.tokens import estimate_tokens

logger = logging.getLogger(__name__)

MIN_OUTPUT_TOKENS = 800
EMPTY_RETRY_MAX_TOKENS = 4096

REASONING_BLOCK_RE = re.compile(
    r"<(think|thinking|reasoning)>.*?</\1>", re.IGNORECASE | re.DOTALL
)
SPECIAL_REASONING_RE = re.compile(
    r"<\|(?:reasoning|thinking)[^|]*\|>.*?<\|/(?:reasoning|thinking)[^|]*\|>",
    re.IGNORECASE | re.DOTALL,
)
OPEN_THINK_RE = re.compile(r"^.*?</think>", re.DOTALL)

QUOTA_LUA = """
local daily_limit = tonumber(ARGV[1])
local user_limit = tonumber(ARGV[2])
local ttl = tonumber(ARGV[3])
local daily_used = tonumber(redis.call('GET', KEYS[1]) or '0')
local user_used = tonumber(redis.call('GET', KEYS[2]) or '0')
if daily_used >= daily_limit then
  return {0, daily_used, user_used, 0}
end
if user_used >= user_limit then
  return {0, daily_used, user_used, 1}
end
local new_daily = redis.call('INCR', KEYS[1])
if new_daily == 1 then redis.call('EXPIRE', KEYS[1], ttl) end
local new_user = redis.call('INCR', KEYS[2])
if new_user == 1 then redis.call('EXPIRE', KEYS[2], ttl) end
return {1, new_daily, new_user, -1}
"""


class LLMError(Exception):
    """Base error for live LLM failures (fail-closed)."""


class LLMUnavailableError(LLMError):
    """No provider produced a usable response."""


class LLMQuotaExceededError(LLMError):
    """The daily global or per-user LLM quota has been reached."""


class LLMEmptyContentError(LLMError):
    """The provider returned no usable content (e.g. reasoning-only output)."""


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status_code: int
    headers: dict[str, str]
    data: dict[str, Any]
    text: str = ""


class ChatTransport(Protocol):
    async def post(
        self,
        url: str,
        *,
        headers: dict[str, str],
        json: dict[str, Any],
        timeout_seconds: float,
    ) -> HttpResponse: ...


class HttpxTransport:
    """Default transport using httpx; never logs headers or payload secrets."""

    async def post(
        self,
        url: str,
        *,
        headers: dict[str, str],
        json: dict[str, Any],
        timeout_seconds: float,
    ) -> HttpResponse:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            response = await client.post(url, headers=headers, json=json)
        try:
            decoded = response.json()
            data = decoded if isinstance(decoded, dict) else {"value": decoded}
        except ValueError:
            data = {}
        return HttpResponse(
            status_code=response.status_code,
            headers=dict(response.headers),
            data=cast(dict[str, Any], data),
            text=response.text,
        )


@dataclass(frozen=True, slots=True)
class ProviderTarget:
    name: str
    base_url: str
    api_key: str
    model: str


@dataclass(frozen=True, slots=True)
class LLMResponse:
    content: str
    input_tokens: int
    output_tokens: int
    provider: str
    model: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


def strip_reasoning_text(text: str) -> str:
    """Remove reasoning blocks some models emit before the final answer."""
    cleaned = REASONING_BLOCK_RE.sub("", text)
    cleaned = SPECIAL_REASONING_RE.sub("", cleaned)
    if "</think>" in cleaned.lower() or "</thinking>" in cleaned.lower():
        cleaned = OPEN_THINK_RE.sub("", cleaned)
    return cleaned.strip()


def extract_json_object(text: str) -> str | None:
    """Extract the first JSON object from text (fenced or surrounded by prose)."""
    cleaned = strip_reasoning_text(text)
    fence = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.IGNORECASE | re.DOTALL)
    if fence is not None:
        cleaned = fence.group(1).strip()
    decoder = json.JSONDecoder()
    for index, char in enumerate(cleaned):
        if char != "{":
            continue
        try:
            obj, end = decoder.raw_decode(cleaned[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return str(cleaned[index : index + end])
    return None


def _content_to_text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for block in cast(list[object], value):
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                block_map = cast(dict[str, object], block)
                text = block_map.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(parts)
    if value is None:
        return ""
    return str(value)


def _parse_tool_calls(raw_calls: object) -> list[dict[str, Any]]:
    if not isinstance(raw_calls, list):
        return []
    parsed: list[dict[str, Any]] = []
    for raw in cast(list[object], raw_calls):
        if not isinstance(raw, dict):
            continue
        call = cast(dict[str, Any], raw)
        function = call.get("function")
        if not isinstance(function, dict):
            continue
        fn = cast(dict[str, Any], function)
        name = str(fn.get("name") or "")
        arguments_raw = fn.get("arguments")
        arguments: dict[str, Any] = {}
        if isinstance(arguments_raw, dict):
            arguments = cast(dict[str, Any], arguments_raw)
        elif isinstance(arguments_raw, str) and arguments_raw.strip():
            try:
                decoded = json.loads(arguments_raw)
            except json.JSONDecodeError:
                decoded = {}
            if isinstance(decoded, dict):
                arguments = cast(dict[str, Any], decoded)
        if name:
            parsed.append({"name": name, "args": arguments})
    return parsed


class LLMClient:
    """OpenAI-compatible chat completions with retries, fallback and quotas."""

    def __init__(
        self,
        settings: Settings,
        *,
        redis: Redis | None = None,
        transport: ChatTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._settings = settings
        self._redis = redis
        self._transport: ChatTransport = transport or HttpxTransport()
        self._sleep = sleep
        self._clock = clock or (lambda: datetime.now(UTC))
        self._rng = secrets.SystemRandom()

    def _targets(self) -> list[ProviderTarget]:
        settings = self._settings
        primary_key = settings.llm_api_key.get_secret_value().strip()
        primary = ProviderTarget(
            name="primary",
            base_url=settings.llm_base_url,
            api_key=primary_key,
            model=settings.llm_model,
        )
        fallback_base = settings.llm_fallback_base_url.strip() or primary.base_url
        fallback_key = (
            settings.llm_fallback_api_key.get_secret_value().strip() or primary_key
        )
        fallback_model = settings.llm_fallback_model.strip()
        targets = [primary]
        if fallback_model and (fallback_base or fallback_key):
            fallback = ProviderTarget(
                name="fallback",
                base_url=fallback_base,
                api_key=fallback_key,
                model=fallback_model,
            )
            if fallback != primary:
                targets.append(fallback)
        return targets

    async def _consume_quota(self, actor_id: str | None) -> None:
        if self._redis is None:
            return
        now = self._clock()
        day = now.strftime("%Y-%m-%d")
        next_day = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        ttl = max(60, int((next_day - now).total_seconds()) + 3600)
        subject = actor_id or "anonymous"
        keys = (
            f"guichet:llm:quota:global:{day}",
            f"guichet:llm:quota:user:{subject}:{day}",
        )
        try:
            result_raw = await self._redis.eval(  # type: ignore[misc]
                QUOTA_LUA,
                2,
                *keys,
                str(self._settings.llm_daily_quota),
                str(self._settings.llm_user_daily_quota),
                str(ttl),
            )
        except Exception as exc:
            logger.warning(
                "llm_quota_backend_failed", extra={"error_type": type(exc).__name__}
            )
            raise LLMUnavailableError("Quota backend unavailable") from exc
        result = cast(list[object], result_raw)
        allowed = int(cast(int, result[0])) == 1
        if not allowed:
            scope = "user" if int(cast(int, result[3])) == 1 else "global"
            logger.warning("llm_quota_exceeded", extra={"scope": scope})
            raise LLMQuotaExceededError(f"Daily LLM quota exceeded ({scope})")

    async def complete(
        self,
        messages: Sequence[dict[str, str]],
        *,
        actor_id: str | None = None,
        max_tokens: int | None = None,
        temperature: float = 0.0,
        response_format: dict[str, Any] | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | None = None,
    ) -> LLMResponse:
        await self._consume_quota(actor_id)
        requested_tokens = max(
            MIN_OUTPUT_TOKENS,
            int(max_tokens or self._settings.llm_max_output_tokens),
        )
        errors: list[str] = []
        for target in self._targets():
            try:
                return await self._complete_target(
                    target,
                    messages,
                    max_tokens=requested_tokens,
                    temperature=temperature,
                    response_format=response_format,
                    tools=tools,
                    tool_choice=tool_choice,
                )
            except LLMError as exc:
                errors.append(f"{target.name}:{type(exc).__name__}")
                logger.warning(
                    "llm_provider_failed",
                    extra={
                        "provider": target.name,
                        "model": target.model,
                        "error_type": type(exc).__name__,
                    },
                )
        raise LLMUnavailableError(
            "All LLM providers failed (" + ", ".join(errors) + ")"
        )

    async def _complete_target(
        self,
        target: ProviderTarget,
        messages: Sequence[dict[str, str]],
        *,
        max_tokens: int,
        temperature: float,
        response_format: dict[str, Any] | None,
        tools: list[dict[str, Any]] | None,
        tool_choice: str | None,
    ) -> LLMResponse:
        settings = self._settings
        attempts = max(1, settings.llm_max_retries + 1)
        current_max_tokens = max_tokens
        last_error: LLMError | None = None
        for attempt in range(attempts):
            payload: dict[str, Any] = {
                "model": target.model,
                "messages": [
                    {"role": message["role"], "content": message["content"]}
                    for message in messages
                ],
                "temperature": temperature,
                "max_tokens": current_max_tokens,
            }
            if response_format is not None:
                payload["response_format"] = response_format
            if tools:
                payload["tools"] = tools
                payload["tool_choice"] = tool_choice or "auto"
            url = target.base_url.rstrip("/") + "/chat/completions"
            headers = {
                "Authorization": f"Bearer {target.api_key}",
                "Content-Type": "application/json",
            }
            retry_after: float | None = None
            retryable = False
            try:
                response = await asyncio.wait_for(
                    self._transport.post(
                        url,
                        headers=headers,
                        json=payload,
                        timeout_seconds=settings.llm_timeout_seconds,
                    ),
                    timeout=settings.llm_timeout_seconds,
                )
            except (TimeoutError, httpx.HTTPError) as exc:
                logger.warning(
                    "llm_transport_error",
                    extra={"provider": target.name, "error_type": type(exc).__name__},
                )
                last_error = LLMUnavailableError("LLM transport timeout or error")
                retryable = True
            except Exception as exc:
                logger.warning(
                    "llm_transport_error",
                    extra={"provider": target.name, "error_type": type(exc).__name__},
                )
                last_error = LLMUnavailableError("LLM transport error")
                retryable = True
            else:
                status_code = response.status_code
                if status_code == 200:
                    parsed = self._parse_response(target, response.data, messages)
                    if parsed is not None:
                        return parsed
                    last_error = LLMEmptyContentError("Empty or invalid LLM response")
                    retryable = True
                    current_max_tokens = min(
                        EMPTY_RETRY_MAX_TOKENS, current_max_tokens * 2
                    )
                elif status_code == 429:
                    last_error = LLMUnavailableError("Rate limited by LLM provider")
                    retryable = True
                    retry_after = _parse_retry_after(response.headers)
                elif 500 <= status_code <= 599:
                    last_error = LLMUnavailableError(
                        f"LLM provider server error ({status_code})"
                    )
                    retryable = True
                else:
                    last_error = LLMUnavailableError(
                        f"LLM provider rejected request ({status_code})"
                    )
                    retryable = False
            if not retryable:
                assert last_error is not None
                raise last_error
            if attempt + 1 < attempts:
                await self._sleep(self._backoff_seconds(attempt, retry_after))
        raise last_error or LLMUnavailableError("LLM provider unavailable")

    def _parse_response(
        self,
        target: ProviderTarget,
        data: dict[str, Any],
        messages: Sequence[dict[str, str]],
    ) -> LLMResponse | None:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            return None
        first = choices[0]
        if not isinstance(first, dict):
            return None
        message = cast(dict[str, Any], first).get("message")
        if not isinstance(message, dict):
            return None
        message_map = cast(dict[str, Any], message)
        content = strip_reasoning_text(_content_to_text(message_map.get("content")))
        tool_calls = _parse_tool_calls(message_map.get("tool_calls"))
        if not content and not tool_calls:
            return None
        usage = data.get("usage")
        input_tokens = 0
        output_tokens = 0
        if isinstance(usage, dict):
            usage_map = cast(dict[str, Any], usage)
            input_tokens = int(
                usage_map.get("prompt_tokens") or usage_map.get("input_tokens") or 0
            )
            output_tokens = int(
                usage_map.get("completion_tokens")
                or usage_map.get("output_tokens")
                or 0
            )
        if input_tokens == 0:
            input_tokens = estimate_tokens(
                "\n".join(message["content"] for message in messages)
            )
        if output_tokens == 0:
            output_tokens = estimate_tokens(content or json.dumps(tool_calls))
        return LLMResponse(
            content=content,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            provider=target.name,
            model=target.model,
            tool_calls=tool_calls,
        )

    def _backoff_seconds(self, attempt: int, retry_after: float | None) -> float:
        settings = self._settings
        base = max(0.0, settings.llm_backoff_base_seconds)
        maximum = max(base, settings.llm_backoff_max_seconds)
        exponential = min(maximum, base * (2**attempt))
        jitter = self._rng.uniform(0.0, exponential) if exponential > 0 else 0.0
        delay = min(maximum, exponential + jitter) if maximum > 0 else 0.0
        if retry_after is not None and retry_after >= 0:
            delay = min(maximum if maximum > 0 else retry_after, max(delay, retry_after))
        return max(0.0, delay)


def _parse_retry_after(headers: dict[str, str]) -> float | None:
    for key, value in headers.items():
        if key.lower() == "retry-after":
            try:
                return max(0.0, float(value))
            except ValueError:
                return None
    return None
