"""Normalize chat answers into clean text (no raw Markdown tables/bold markers)."""

from __future__ import annotations

import re

from app.core.llm_client import strip_reasoning_text

TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")
HEADING_RE = re.compile(r"^\s*#{1,6}\s+")
BULLET_RE = re.compile(r"^\s*\d+[.)]\s+|^\s*[-*+]\s+")
BOLD_RE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`([^`]+)`")


def _strip_inline(value: str) -> str:
    cleaned = BOLD_RE.sub(lambda match: match.group(1) or match.group(2) or "", value)
    cleaned = INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = cleaned.replace("**", "").replace("__", "")
    return " ".join(cleaned.split())


def _split_row(line: str) -> list[str]:
    return [_strip_inline(cell) for cell in line.strip().strip("|").split("|")]


def _format_table(rows: list[list[str]]) -> list[str]:
    if not rows:
        return []
    header = rows[0]
    data_rows = rows[1:] if len(rows) > 1 else []
    if not data_rows:
        return [_strip_inline(" · ".join(header))]
    entries: list[str] = []
    for row in data_rows:
        if not any(cell for cell in row):
            continue
        parts: list[str] = []
        for index, cell in enumerate(row):
            if not cell:
                continue
            label = header[index] if index < len(header) and header[index] else None
            parts.append(f"{label} : {cell}" if label else cell)
        entries.append("• " + " · ".join(parts))
    return entries


def clean_chat_answer(answer: str) -> str:
    """Return readable French text: no ``**`` markers and no raw ``|`` tables."""
    text = strip_reasoning_text(answer.replace("\r\n", "\n").replace("\r", "\n"))
    lines = text.split("\n")
    output: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if TABLE_ROW_RE.match(line):
            table_rows: list[list[str]] = []
            while index < len(lines) and TABLE_ROW_RE.match(lines[index]):
                candidate = lines[index].strip()
                if not TABLE_SEPARATOR_RE.match(candidate) or "-" not in candidate:
                    table_rows.append(_split_row(candidate))
                index += 1
            for entry in _format_table(table_rows):
                output.append(entry)
            continue
        if not stripped:
            if output and output[-1] != "":
                output.append("")
            index += 1
            continue
        if stripped.startswith("```"):
            index += 1
            continue
        if HEADING_RE.match(line):
            stripped = HEADING_RE.sub("", line).strip()
        if stripped.startswith(">"):
            stripped = stripped.lstrip(">").strip()
        bullet_match = BULLET_RE.match(line)
        if bullet_match is not None:
            item = _strip_inline(line[bullet_match.end() :])
            if item:
                output.append(f"• {item}")
            index += 1
            continue
        cleaned = _strip_inline(stripped)
        cleaned = cleaned.replace("|", " · ")
        cleaned = re.sub(r"\s*·\s*(?:\s*·\s*)+", " · ", cleaned)
        if cleaned:
            output.append(cleaned)
        index += 1
    result = "\n".join(output).strip()
    return re.sub(r"\n{3,}", "\n\n", result)
