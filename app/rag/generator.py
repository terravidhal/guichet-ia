"""Grounded answer generation with citation enforcement.

Two implementations share the same contract:
- ``DemoAnswerGenerator`` is deterministic and extractive (no network, no key);
- ``LiveAnswerGenerator`` calls an OpenAI-compatible chat model through
  LangChain and rejects any answer whose citations are not a subset of the
  retrieved passages. Failures are explicit (no silent fallback to demo).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

from app.core.config import Settings
from app.core.llm_client import LLMClient, LLMError
from app.core.metrics import (
    LLM_CALL_DURATION_SECONDS,
    LLM_CALLS_TOTAL,
    RAG_GENERATION_DURATION_SECONDS,
)
from app.core.tokens import estimate_tokens
from app.guardrails.formatting import clean_chat_answer
from app.guardrails.redaction import redact_text
from app.rag.retrieval import RetrievedPassage, filter_query_terms

logger = logging.getLogger(__name__)

REFUSAL_MESSAGE = (
    "Je ne trouve pas de passage pertinent dans le corpus documentaire de PariDemo "
    "pour répondre à cette question. Aucune réponse n'est inventée ; veuillez "
    "escalader à un superviseur ou préciser la demande."
)

CITATION_RE = re.compile(r"\[([^\[\]§]+?)\s+§\s+([^\[\]]+?)\]")
WORD_RE = re.compile(r"[0-9A-Za-zÀ-ÖØ-öø-ÿŒœ]+")


class AnswerGenerationError(Exception):
    """The configured LLM could not produce an answer (fail-closed)."""


class GroundingViolationError(AnswerGenerationError):
    """The LLM answer cited passages that were not retrieved."""


@dataclass(frozen=True, slots=True)
class GeneratedAnswer:
    answer: str
    citations: list[str]
    refused: bool = False
    input_tokens: int = 0
    output_tokens: int = 0


class AnswerGenerator(Protocol):
    async def generate(
        self,
        question: str,
        passages: list[RetrievedPassage],
        actor_id: str | None = None,
    ) -> GeneratedAnswer: ...


def _question_tokens(question: str) -> set[str]:
    return {
        token
        for token in filter_query_terms(question).split()
        if token
    }


def _strip_markdown_inline(value: str) -> str:
    cleaned = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2) or "", value)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    return " ".join(cleaned.replace("**", "").replace("__", "").split())


def _body_units(content: str) -> list[str]:
    """Split a passage body into clean citable units (no raw Markdown tables)."""
    lines = content.splitlines()
    units: list[str] = []
    paragraph: list[str] = []
    table_rows: list[list[str]] = []

    def flush_paragraph() -> None:
        if not paragraph:
            return
        text = " ".join(paragraph).strip()
        paragraph.clear()
        text = re.sub(r"^(?:[-*+]|\d+\.)\s+", "", text)
        if not text:
            return
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            cleaned = _strip_markdown_inline(sentence)
            if len(cleaned) >= 20:
                units.append(cleaned)

    def flush_table() -> None:
        if not table_rows:
            return
        rows = [row for row in table_rows if any(cell for cell in row)]
        table_rows.clear()
        if not rows:
            return
        header = rows[0]
        data_rows = rows[1:] if len(rows) > 1 else []
        if not data_rows:
            text = _strip_markdown_inline(" · ".join(header))
            if text:
                units.append(text)
            return
        for row in data_rows:
            parts: list[str] = []
            for index, cell in enumerate(row):
                if not cell:
                    continue
                label = header[index] if index < len(header) and header[index] else None
                parts.append(f"{label} : {cell}" if label else cell)
            if parts:
                units.append(" · ".join(parts))

    for raw_line in lines:
        stripped = raw_line.strip()
        is_table = stripped.startswith("|") and stripped.endswith("|")
        if is_table:
            flush_paragraph()
            if not re.match(r"^\|[\s:|-]+\|$", stripped) or "-" not in stripped:
                cells = [
                    _strip_markdown_inline(cell)
                    for cell in stripped.strip("|").split("|")
                ]
                table_rows.append(cells)
            continue
        flush_table()
        if not stripped or stripped.startswith("#") or stripped.startswith("```"):
            flush_paragraph()
            continue
        if re.match(r"^(?:[-*+]|\d+\.)\s+", stripped):
            flush_paragraph()
            cleaned = _strip_markdown_inline(
                re.sub(r"^(?:[-*+]|\d+\.)\s+", "", stripped)
            )
            if len(cleaned) >= 15:
                units.append(cleaned)
            continue
        paragraph.append(stripped.lstrip("> ").strip())
    flush_table()
    flush_paragraph()
    return units


def _unit_score(
    unit: str,
    question_tokens: set[str],
    numbers: list[str],
    passage_bonus: int,
) -> int:
    unit_tokens = {token.casefold() for token in WORD_RE.findall(unit)}
    overlap = sum(
        1
        for question_token in question_tokens
        if any(
            question_token == unit_token
            or (len(question_token) >= 4 and len(unit_token) >= 4
                and question_token[:4] == unit_token[:4])
            for unit_token in unit_tokens
        )
    )
    number_bonus = sum(1 for number in numbers if number in unit_tokens)
    return overlap * 2 + number_bonus + passage_bonus


class DemoAnswerGenerator:
    """Deterministic extractive answer built only from retrieved passages."""

    def __init__(self, latency_ms: int = 0) -> None:
        self._mode = "demo"
        self._latency_seconds = max(0, latency_ms) / 1000.0

    async def generate(
        self,
        question: str,
        passages: list[RetrievedPassage],
        actor_id: str | None = None,
    ) -> GeneratedAnswer:
        started = time.perf_counter()
        if self._latency_seconds > 0:
            await asyncio.sleep(self._latency_seconds)
        input_tokens = estimate_tokens(
            question + "\n" + "\n".join(passage.content for passage in passages)
        )
        try:
            tokens = _question_tokens(question)
            numbers = [token for token in WORD_RE.findall(question) if token.isdigit()]
            scored_units: list[tuple[int, int, int, str]] = []
            for passage_index, passage in enumerate(passages[:5]):
                units = _body_units(passage.content)
                passage_bonus = max(0, 3 - passage_index)
                for unit_index, unit in enumerate(units):
                    score = _unit_score(
                        unit, tokens, numbers, passage_bonus=passage_bonus
                    )
                    if score > passage_bonus or (
                        passage_index == 0 and units and passage_bonus > 0
                    ):
                        scored_units.append(
                            (score, passage_index, unit_index, unit)
                        )
            selected: list[tuple[int, int, str]] = []
            if scored_units:
                best = sorted(
                    scored_units,
                    key=lambda item: (-item[0], item[1], item[2]),
                )[:5]
                selected = [(item[1], item[2], item[3]) for item in best]
            else:
                first_units = _body_units(passages[0].content)[:4]
                selected = [(0, index, unit) for index, unit in enumerate(first_units)]

            by_passage: dict[int, list[tuple[int, str]]] = {}
            for passage_index, unit_index, unit in selected:
                by_passage.setdefault(passage_index, []).append((unit_index, unit))

            parts: list[str] = []
            citations: list[str] = []
            for passage_index in sorted(by_passage):
                ordered = [
                    unit
                    for _, unit in sorted(by_passage[passage_index], key=lambda item: item[0])
                ]
                excerpt = " ".join(ordered)
                if len(excerpt) > 450:
                    excerpt = excerpt[:447].rstrip() + "…"
                passage = passages[passage_index]
                parts.append(f"{excerpt} {passage.citation}")
                if passage.citation not in citations:
                    citations.append(passage.citation)
                if len(parts) >= 4:
                    break
            if not parts:
                refusal = REFUSAL_MESSAGE
                return GeneratedAnswer(
                    answer=refusal,
                    citations=[],
                    refused=True,
                    input_tokens=input_tokens,
                    output_tokens=estimate_tokens(refusal),
                )
            answer = clean_chat_answer("D'après le corpus interne : " + " ".join(parts))
            return GeneratedAnswer(
                answer=answer,
                citations=citations,
                input_tokens=input_tokens,
                output_tokens=estimate_tokens(answer),
            )
        finally:
            RAG_GENERATION_DURATION_SECONDS.labels(llm_mode=self._mode).observe(
                time.perf_counter() - started
            )


def _build_grounding_messages(
    question: str, passages: list[RetrievedPassage]
) -> tuple[str, str]:
    system_prompt = (
        "Tu es le composant documentaire de Guichet IA, l'assistant interne de "
        "l'opérateur fictif PariDemo. Tu réponds en français, uniquement à partir "
        "des passages fournis.\n"
        "Règles strictes :\n"
        "1. Chaque affirmation factuelle doit être suivie d'une citation exacte "
        "copiée du passage, au format [identifiant_document § section].\n"
        "2. N'invente aucune citation et n'utilise que des citations présentes dans "
        "les passages.\n"
        "3. Si les passages ne permettent pas de répondre, réponds exactement REFUS.\n"
        "4. Ne donne aucun conseil de pari, aucune prédiction de gain et aucune "
        "promesse commerciale.\n"
        "5. Réponds en phrases claires ; n'utilise ni gras Markdown (**), ni "
        "tableau Markdown (|).\n"
    )
    blocks: list[str] = []
    for index, passage in enumerate(passages, start=1):
        blocks.append(
            f"Passage {index} — {passage.citation}\n{passage.content.strip()}"
        )
    safe_question = redact_text(question)
    human_prompt = (
        "\n\n".join(blocks)
        + f"\n\nQuestion : {safe_question}\n\nRéponse sourcée :"
    )
    return system_prompt, human_prompt


class LiveAnswerGenerator:
    """OpenAI-compatible client with strict post-generation grounding checks."""

    def __init__(
        self,
        settings: Settings,
        client: LLMClient | None = None,
        redis: Any | None = None,
    ) -> None:
        self._settings = settings
        self._mode = "live"
        self._client = client or LLMClient(settings, redis=redis)

    async def generate(
        self,
        question: str,
        passages: list[RetrievedPassage],
        actor_id: str | None = None,
    ) -> GeneratedAnswer:
        started = time.perf_counter()
        try:
            raw_result = await self._call_llm(question, passages, actor_id=actor_id)
            if isinstance(raw_result, tuple):
                answer_text, input_tokens, output_tokens = raw_result
            else:
                answer_text = raw_result
                input_tokens = estimate_tokens(
                    question + "\n" + "\n".join(p.content for p in passages)
                )
                output_tokens = estimate_tokens(answer_text)
        except AnswerGenerationError:
            LLM_CALLS_TOTAL.labels(mode=self._mode, outcome="error").inc()
            raise
        except Exception as exc:
            LLM_CALLS_TOTAL.labels(mode=self._mode, outcome="error").inc()
            logger.warning(
                "rag_llm_call_failed",
                extra={"error_type": type(exc).__name__},
            )
            raise AnswerGenerationError("LLM call failed") from exc
        finally:
            LLM_CALL_DURATION_SECONDS.labels(mode=self._mode).observe(
                time.perf_counter() - started
            )
            RAG_GENERATION_DURATION_SECONDS.labels(llm_mode=self._mode).observe(
                time.perf_counter() - started
            )

        stripped = clean_chat_answer(answer_text)
        if stripped == "REFUS" or not stripped:
            return GeneratedAnswer(
                answer=REFUSAL_MESSAGE,
                citations=[],
                refused=True,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )

        allowed = {passage.citation for passage in passages}
        found: list[str] = []
        for match in CITATION_RE.finditer(stripped):
            citation = f"[{match.group(1).strip()} § {match.group(2).strip()}]"
            if citation not in allowed:
                logger.warning(
                    "rag_ungrounded_citation",
                    extra={"citation": citation},
                )
                raise GroundingViolationError("Citation not present in passages")
            if citation not in found:
                found.append(citation)
        if not found:
            raise GroundingViolationError("Answer has no citation")
        LLM_CALLS_TOTAL.labels(mode=self._mode, outcome="success").inc()
        return GeneratedAnswer(
            answer=stripped,
            citations=found,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    async def _call_llm(
        self,
        question: str,
        passages: list[RetrievedPassage],
        actor_id: str | None = None,
    ) -> str | tuple[str, int, int]:
        settings = self._settings
        system_prompt, human_prompt = _build_grounding_messages(question, passages)
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": human_prompt},
        ]
        try:
            response = await self._client.complete(
                messages,
                actor_id=actor_id,
                max_tokens=settings.llm_max_output_tokens,
            )
        except LLMError as exc:
            logger.warning(
                "rag_llm_client_failed", extra={"error_type": type(exc).__name__}
            )
            raise AnswerGenerationError("LLM call failed") from exc
        text = response.content
        input_tokens = response.input_tokens or estimate_tokens(
            system_prompt + "\n" + human_prompt
        )
        output_tokens = response.output_tokens or estimate_tokens(text)
        return text, input_tokens, output_tokens


def build_answer_generator(
    settings: Settings, redis: Any | None = None
) -> AnswerGenerator:
    if settings.llm_mode == "live":
        return LiveAnswerGenerator(settings, redis=redis)
    return DemoAnswerGenerator(latency_ms=settings.demo_llm_latency_ms)
