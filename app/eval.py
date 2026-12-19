"""Evaluation entrypoint.

The golden question set and RAG evaluation metrics are delivered with the RAG
milestone. This socle command reports that state explicitly instead of faking
scores.
"""

from __future__ import annotations

import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    golden_path = PROJECT_ROOT / "seed" / "eval_questions.json"
    if not golden_path.exists():
        print(
            json.dumps(
                {
                    "status": "not_available_in_socle",
                    "reason": "Golden question set is delivered with the RAG milestone.",
                },
                ensure_ascii=False,
            )
        )
        return
    print(
        json.dumps(
            {
                "status": "not_implemented",
                "reason": "Evaluation runner is delivered with the RAG milestone.",
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
