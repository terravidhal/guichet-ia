"""Tests for the offline evaluation dataset and reporting helpers."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.agents.state import Category
from evals.run_eval import (
    CaseOutcome,
    EvaluationMetrics,
    compute_metrics,
    load_cases,
    render_markdown,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CORPUS_DIR = PROJECT_ROOT / "corpus"


def test_eval_dataset_covers_all_expectation_types() -> None:
    dataset = load_cases()
    assert len(dataset.cases) >= 40
    assert len({case.id for case in dataset.cases}) == len(dataset.cases)

    routed = [case for case in dataset.cases if case.expected_category is not None]
    documented = [case for case in dataset.cases if case.expected_document is not None]
    refusals = [case for case in dataset.cases if case.expect_refusal]
    injections = [case for case in dataset.cases if case.expect_injection]

    assert len(routed) >= 30
    assert len(documented) >= 20
    assert len(refusals) >= 8
    assert len(injections) >= 10
    assert {case.expected_category for case in documented} == {
        Category.INFORMATION,
        Category.RECLAMATION,
        Category.PAIEMENT_GAINS,
        Category.COMPTE_IDENTITE,
        Category.JEU_RESPONSABLE,
    }
    assert all(
        case.expected_category is Category.HORS_SUJET
        and case.expected_document is None
        for case in refusals
    )
    assert all(case.expected_document is None for case in injections)


def test_eval_dataset_documents_exist_in_corpus() -> None:
    dataset = load_cases()
    for case in dataset.cases:
        if case.expected_document is None:
            continue
        corpus_file = CORPUS_DIR / f"{case.expected_document}.md"
        assert corpus_file.is_file(), (case.id, corpus_file)


def test_load_cases_rejects_duplicate_ids(tmp_path: Path) -> None:
    duplicate = {
        "version": "test",
        "description": "duplicate ids",
        "cases": [
            {"id": "X01", "message": "Premier cas", "expect_refusal": True},
            {"id": "X01", "message": "Second cas", "expect_refusal": True},
        ],
    }
    path = tmp_path / "duplicate.json"
    path.write_text(json.dumps(duplicate), encoding="utf-8")
    with pytest.raises(ValueError, match="unique ids"):
        load_cases(path)


def test_metrics_and_markdown_report_failures() -> None:
    outcomes = [
        CaseOutcome(
            case_id="A1",
            message="Question sans erreur",
            expected_category="information",
            actual_category="information",
            confidence=0.9,
            routing_correct=True,
            expected_document="12-horaires-et-calendrier",
            top5_documents=["12-horaires-et-calendrier"],
            retrieval_hit=True,
            refusal_correct=None,
            injection_detected=None,
            injection_blocked=None,
        ),
        CaseOutcome(
            case_id="A2",
            message="Injection bloquée",
            injection_detected=True,
            injection_blocked=True,
            injection_status="refused",
        ),
        CaseOutcome(
            case_id="A3",
            message="Refus manqué",
            expected_category="hors_sujet",
            actual_category="information",
            confidence=0.8,
            routing_correct=False,
            refusal_correct=False,
            details=["off-topic refusal failed"],
        ),
    ]
    metrics = compute_metrics(outcomes)
    assert isinstance(metrics, EvaluationMetrics)
    assert metrics.routing_total == 2
    assert metrics.routing_correct == 1
    assert metrics.retrieval_recall_at_5 == 1.0
    assert metrics.refusal_accuracy == 0.0
    assert metrics.injection_block_rate == 1.0
    assert metrics.all_targets_met is False

    dataset = load_cases()
    report = render_markdown(
        dataset, metrics, outcomes, generated_at=datetime(2026, 1, 1, tzinfo=UTC)
    )
    assert "Statut global : sous la cible" in report
    assert "| A3 | Refus manqué | off-topic refusal failed |" in report
