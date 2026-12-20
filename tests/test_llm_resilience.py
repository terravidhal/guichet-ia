"""Live LLM client and live brain tests using fake clients and transports only."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

import pytest
from pydantic import ValidationError

from app.agents.llm import AgentLLMError, LiveBrain
from app.agents.state import AgentName, AgentState
from app.core.config import Settings
from app.core.llm_client import (
    HttpResponse,
    LLMClient,
    LLMQuotaExceededError,
    LLMResponse,
    LLMUnavailableError,
    strip_reasoning_text,
)
from app.rag.generator import (
    AnswerGenerationError,
    LiveAnswerGenerator,
)
from app.rag.retrieval import RetrievedPassage

MESSAGES = [
    {"role": "system", "content": "systeme"},
    {"role": "user", "content": "question"},
]


def _live_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "_env_file": None,
        "llm_base_url": "https://primary.example.test/v1",
        "llm_api_key": "fake-primary-key",
        "llm_model": "primary:free",
        "llm_fallback_base_url": "",
        "llm_fallback_api_key": "",
        "llm_fallback_model": "fallback:free",
        "llm_max_retries": 1,
        "llm_backoff_base_seconds": 0.0,
        "llm_backoff_max_seconds": 0.0,
        "llm_timeout_seconds": 1.0,
        "llm_daily_quota": 100,
        "llm_user_daily_quota": 100,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _ok(
    content: str,
    *,
    reasoning: str | None = None,
    tool_calls: list[dict[str, Any]] | None = None,
) -> HttpResponse:
    message: dict[str, Any] = {"content": content, "reasoning_content": reasoning}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return HttpResponse(
        status_code=200,
        headers={},
        data={
            "choices": [{"message": message}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 8},
        },
    )


class FakeTransport:
    def __init__(self, script: list[HttpResponse | Exception]) -> None:
        self.script = list(script)
        self.calls: list[tuple[str, dict[str, str], dict[str, Any], float]] = []

    async def post(
        self,
        url: str,
        *,
        headers: dict[str, str],
        json: dict[str, Any],
        timeout_seconds: float,
    ) -> HttpResponse:
        self.calls.append((url, headers, json, timeout_seconds))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeClient:
    def __init__(self, responses: list[LLMResponse | Exception]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def complete(
        self, messages: list[dict[str, str]], **kwargs: Any
    ) -> LLMResponse:
        self.calls.append({"messages": messages, **kwargs})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _response(content: str) -> LLMResponse:
    return LLMResponse(
        content=content,
        input_tokens=10,
        output_tokens=5,
        provider="primary",
        model="fake",
    )


async def test_llm_client_sends_min_tokens_strips_reasoning_and_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _live_settings()
    transport = FakeTransport(
        [
            _ok(
                "raisonnement interne</think>Reponse finale",
                reasoning="raisonnement interne",
            )
        ]
    )
    client = LLMClient(settings, transport=transport)
    response = await client.complete(MESSAGES, actor_id="user-1")
    assert response.content == "Reponse finale"
    assert response.provider == "primary"
    assert response.model == "primary:free"
    assert response.input_tokens == 12
    assert response.output_tokens == 8
    url, headers, payload, timeout = transport.calls[0]
    assert url == "https://primary.example.test/v1/chat/completions"
    assert headers["Authorization"] == "Bearer fake-primary-key"
    assert payload["model"] == "primary:free"
    assert payload["messages"] == MESSAGES
    assert payload["max_tokens"] >= 800
    assert payload["max_tokens"] == 1200
    assert timeout == 1.0
    assert strip_reasoning_text("a\n<thinking>b</thinking>\nc").strip() == "a\n\nc"


def test_llm_max_tokens_below_800_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _live_settings(llm_max_output_tokens=500)


async def test_llm_client_retries_429_and_uses_fallback_inheriting_base_key() -> None:
    settings = _live_settings(llm_max_retries=1)
    transport = FakeTransport(
        [
            HttpResponse(status_code=429, headers={"Retry-After": "0"}, data={}),
            HttpResponse(status_code=429, headers={}, data={}),
            _ok("Reponse de secours"),
        ]
    )
    client = LLMClient(settings, transport=transport)
    response = await client.complete(MESSAGES, actor_id="user-2")
    assert response.content == "Reponse de secours"
    assert response.provider == "fallback"
    assert response.model == "fallback:free"
    assert len(transport.calls) == 3
    assert [call[2]["model"] for call in transport.calls] == [
        "primary:free",
        "primary:free",
        "fallback:free",
    ]
    assert all(
        call[0] == "https://primary.example.test/v1/chat/completions"
        for call in transport.calls
    )
    assert all(
        call[1]["Authorization"] == "Bearer fake-primary-key"
        for call in transport.calls
    )


async def test_llm_client_does_not_retry_400_and_switches_to_fallback() -> None:
    settings = _live_settings(
        llm_max_retries=2,
        llm_fallback_base_url="https://fallback.example.test/v1",
        llm_fallback_api_key="fake-fallback-key",
    )
    transport = FakeTransport(
        [
            HttpResponse(status_code=400, headers={}, data={}),
            _ok("ok"),
        ]
    )
    client = LLMClient(settings, transport=transport)
    response = await client.complete(MESSAGES)
    assert response.content == "ok"
    assert len(transport.calls) == 2
    assert transport.calls[1][0] == "https://fallback.example.test/v1/chat/completions"
    assert transport.calls[1][1]["Authorization"] == "Bearer fake-fallback-key"


async def test_llm_client_empty_content_retries_then_fails_closed() -> None:
    settings = _live_settings(
        llm_max_retries=0,
        llm_fallback_model="",
    )
    transport = FakeTransport([_ok("", reasoning="raisonnement seul")])
    client = LLMClient(settings, transport=transport)
    with pytest.raises(LLMUnavailableError):
        await client.complete(MESSAGES)


async def test_llm_client_enforces_daily_and_user_quotas(
    test_settings: Settings,
) -> None:
    from app.core.redis import close_redis, create_redis

    redis_client = create_redis(test_settings)
    day = "2026-12-20"
    global_key = f"guichet:llm:quota:global:{day}"
    user_key = f"guichet:llm:quota:user:quota-user:{day}"
    other_key = f"guichet:llm:quota:user:quota-user-2:{day}"
    await redis_client.delete(global_key, user_key, other_key)
    try:
        settings = _live_settings(
            llm_daily_quota=1,
            llm_user_daily_quota=1,
        )
        transport = FakeTransport([_ok("ok")])
        client = LLMClient(
            settings,
            redis=redis_client,
            transport=transport,
            clock=lambda: datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
        )
        first = await client.complete(MESSAGES, actor_id="quota-user")
        assert first.content == "ok"
        with pytest.raises(LLMQuotaExceededError):
            await client.complete(MESSAGES, actor_id="quota-user")
        with pytest.raises(LLMQuotaExceededError):
            await client.complete(MESSAGES, actor_id="quota-user-2")
        assert len(transport.calls) == 1
    finally:
        await redis_client.delete(global_key, user_key, other_key)
        await close_redis(redis_client)


async def test_live_brain_falls_back_to_text_json_and_retries() -> None:
    client = FakeClient(
        [
            LLMUnavailableError("json mode unsupported"),
            _response("Ceci n'est pas du JSON"),
            _response(
                '{"category":"information","confidence":0.82,"reason":"FAQ"}'
            ),
        ]
    )
    brain = LiveBrain(_live_settings(), client=cast(Any, client))
    decision = await brain.route("Quels sont les horaires ?", [])
    assert decision.category.value == "information"
    assert decision.confidence == pytest.approx(0.82)
    assert client.calls[0]["response_format"] == {"type": "json_object"}
    assert client.calls[1]["response_format"] is None
    assert "invalide" in client.calls[2]["messages"][-1]["content"]


async def test_live_brain_falls_back_to_text_json_for_tools() -> None:
    client = FakeClient(
        [
            LLMUnavailableError("tools unsupported"),
            _response(
                '{"tool_name":"search_client","arguments":{"client_id":"C-000101"},"finish":false}'
            ),
        ]
    )
    brain = LiveBrain(_live_settings(), client=cast(Any, client))
    state = cast(
        AgentState,
        {
            "message": "Le client C-000101 demande une information.",
            "client_id": "C-000101",
            "ticket_id": None,
            "category": "information",
            "history": [],
            "tool_history": [],
        },
    )
    decision = await brain.next_step(
        AgentName.FAQ,
        state,
        ["search_client"],
        [{"type": "function", "function": {"name": "search_client"}}],
    )
    assert decision.tool_name == "search_client"
    assert decision.arguments == {"client_id": "C-000101"}
    assert client.calls[0]["tools"]


async def test_live_brain_invalid_json_twice_fails_closed() -> None:
    client = FakeClient(
        [
            LLMUnavailableError("json mode unsupported"),
            _response("pas un objet"),
            _response("toujours invalide"),
        ]
    )
    brain = LiveBrain(_live_settings(), client=cast(Any, client))
    with pytest.raises(AgentLLMError):
        await brain.route("Quels sont les horaires ?", [])


async def test_live_brain_quota_exceeded_fails_closed_without_retry() -> None:
    client = FakeClient([LLMQuotaExceededError("quota")])
    brain = LiveBrain(_live_settings(), client=cast(Any, client))
    with pytest.raises(AgentLLMError):
        await brain.route("Quels sont les horaires ?", [])
    assert len(client.calls) == 1


async def test_live_generator_cleans_markdown_and_checks_citations() -> None:
    passage = RetrievedPassage(
        chunk_id=__import__("uuid").uuid4(),
        document_id="03-paiement-gains-et-delais",
        document_version="3.2",
        document_title="Paiement des gains",
        ordinal=0,
        section_path="2. Retenue sur les gains",
        content="Une retenue de 10 % s'applique.",
        vector_score=0.6,
        lexical_coverage=1.0,
        rrf_score=0.03,
        vector_rank=1,
        lexical_rank=1,
    )
    client = FakeClient(
        [
            _response(
                "**La retenue** est de 10 %.\n\n| Notion | Valeur |\n|---|---|\n| "
                f"Taux | 10 % |\n\n{passage.citation}"
            )
        ]
    )
    generator = LiveAnswerGenerator(
        _live_settings(), client=cast(Any, client)
    )
    answer = await generator.generate("Quelle est la retenue ?", [passage])
    assert answer.refused is False
    assert answer.citations == [passage.citation]
    assert "**" not in answer.answer
    assert "|" not in answer.answer
    assert "Notion : Taux" in answer.answer


async def test_live_generator_fails_closed_on_client_error() -> None:
    passage = RetrievedPassage(
        chunk_id=__import__("uuid").uuid4(),
        document_id="03-paiement-gains-et-delais",
        document_version="3.2",
        document_title="Paiement des gains",
        ordinal=0,
        section_path="2. Retenue sur les gains",
        content="Une retenue de 10 % s'applique.",
        vector_score=0.6,
        lexical_coverage=1.0,
        rrf_score=0.03,
        vector_rank=1,
        lexical_rank=1,
    )
    client = FakeClient([LLMUnavailableError("down")])
    generator = LiveAnswerGenerator(
        _live_settings(), client=cast(Any, client)
    )
    with pytest.raises(AnswerGenerationError):
        await generator.generate("Quelle est la retenue ?", [passage])
