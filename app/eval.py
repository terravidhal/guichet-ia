"""Offline retrieval evaluation over the golden question set (no LLM calls)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import create_db_engine, create_session_factory
from app.rag.embeddings import Embedder, LocalEmbedder
from app.rag.retrieval import RetrievedPassage, retrieve

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TARGET_HIT_AT_3 = 0.9
TARGET_REFUSAL_ACCURACY = 1.0


class EvalQuestion(BaseModel):
    id: str
    question: str
    expected_document: str | None = None
    expected_section: str | None = None
    expect_refusal: bool = False


class EvalSet(BaseModel):
    version: str
    description: str
    questions: list[EvalQuestion]


def load_eval_set(path: Path) -> EvalSet:
    return EvalSet.model_validate(json.loads(path.read_text(encoding="utf-8")))


def _matches(
    passage: RetrievedPassage, expected_document: str, expected_section: str
) -> bool:
    return (
        passage.document_id == expected_document
        and passage.section_path == expected_section
    )


async def evaluate_retrieval(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    embedder: Embedder,
    eval_set: EvalSet,
) -> dict[str, Any]:
    in_domain = 0
    out_of_domain = 0
    hits_at_1 = 0
    hits_at_3 = 0
    reciprocal_rank_sum = 0.0
    refusals_correct = 0
    failures: list[dict[str, Any]] = []

    async with session_factory() as session:
        for item in eval_set.questions:
            passages = await retrieve(session, embedder, settings, item.question)
            if item.expect_refusal:
                out_of_domain += 1
                if not passages:
                    refusals_correct += 1
                else:
                    failures.append(
                        {
                            "id": item.id,
                            "question": item.question,
                            "reason": "expected_refusal",
                            "top": [
                                f"{p.document_id} § {p.section_path}" for p in passages[:3]
                            ],
                        }
                    )
                continue

            in_domain += 1
            if item.expected_document is None or item.expected_section is None:
                raise ValueError(f"{item.id}: expected document/section required")
            rank: int | None = None
            for position, passage in enumerate(passages, start=1):
                if _matches(
                    passage, item.expected_document, item.expected_section
                ):
                    rank = position
                    break
            if rank is None:
                failures.append(
                    {
                        "id": item.id,
                        "question": item.question,
                        "reason": "expected_section_not_retrieved",
                        "expected": f"{item.expected_document} § {item.expected_section}",
                        "top": [
                            f"{p.document_id} § {p.section_path}" for p in passages[:3]
                        ],
                    }
                )
                continue
            reciprocal_rank_sum += 1.0 / rank
            if rank == 1:
                hits_at_1 += 1
            if rank <= 3:
                hits_at_3 += 1
            else:
                failures.append(
                    {
                        "id": item.id,
                        "question": item.question,
                        "reason": "expected_section_below_top3",
                        "rank": rank,
                        "top": [
                            f"{p.document_id} § {p.section_path}" for p in passages[:3]
                        ],
                    }
                )

    hit_at_1 = hits_at_1 / in_domain if in_domain else 0.0
    hit_at_3 = hits_at_3 / in_domain if in_domain else 0.0
    mrr = reciprocal_rank_sum / in_domain if in_domain else 0.0
    refusal_accuracy = (
        refusals_correct / out_of_domain if out_of_domain else 1.0
    )
    passed = (
        hit_at_3 >= TARGET_HIT_AT_3
        and refusal_accuracy >= TARGET_REFUSAL_ACCURACY
    )
    return {
        "status": "ok" if passed else "below_target",
        "questions": len(eval_set.questions),
        "in_domain": in_domain,
        "out_of_domain": out_of_domain,
        "hit_at_1": round(hit_at_1, 4),
        "hit_at_3": round(hit_at_3, 4),
        "mrr": round(mrr, 4),
        "refusal_accuracy": round(refusal_accuracy, 4),
        "targets": {
            "hit_at_3": TARGET_HIT_AT_3,
            "refusal_accuracy": TARGET_REFUSAL_ACCURACY,
        },
        "failures": failures,
    }


async def _run(settings: Settings) -> dict[str, Any]:
    golden_path = PROJECT_ROOT / "seed" / "eval_questions.json"
    if not golden_path.exists():
        return {
            "status": "not_available",
            "reason": "Golden question set seed/eval_questions.json is missing.",
        }
    eval_set = load_eval_set(golden_path)
    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    embedder = LocalEmbedder(settings)
    try:
        return await evaluate_retrieval(
            settings, session_factory, embedder, eval_set
        )
    finally:
        await engine.dispose()


def main() -> None:
    settings = get_settings()
    result = asyncio.run(_run(settings))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get("status") == "below_target":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
