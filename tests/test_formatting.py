"""Chat answer formatting: clean prose/lists/tables without raw Markdown or XSS."""

from __future__ import annotations

from app.guardrails.formatting import clean_chat_answer


def test_clean_chat_answer_removes_markdown_bold_and_pipe_tables() -> None:
    raw = (
        "**La retenue** est de 10 %.\n\n"
        "| Notion | Valeur |\n"
        "|---|---|\n"
        "| Seuil | 500 000 FCFA |\n"
        "| Taux | 10 % |\n\n"
        "- premier point\n"
        "- second point"
    )
    cleaned = clean_chat_answer(raw)
    assert "**" not in cleaned
    assert "|" not in cleaned
    assert "La retenue est de 10 %." in cleaned
    assert "• Notion : Seuil · Valeur : 500 000 FCFA" in cleaned
    assert "• premier point" in cleaned
    assert "• second point" in cleaned


def test_clean_chat_answer_keeps_comments_as_text_not_html() -> None:
    raw = "<script>alert(1)</script> **texte** & <img src=x onerror=alert(1)>"
    cleaned = clean_chat_answer(raw)
    assert "**" not in cleaned
    assert "<script>" in cleaned
    assert "<img" in cleaned
    assert "texte" in cleaned
