"""Deterministic Markdown chunking by headings with character overlap.

The corpus is made of French Markdown documents whose ``##``/``###`` headings are
the sections cited in answers. Each section keeps its heading in the indexed
content so full-text search can match section titles (for example FAQ questions).
Sections longer than ``chunk_max_chars`` are split with ``chunk_overlap_chars``
of overlap so a sentence spanning a boundary is still retrievable.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

HEADING_RE = re.compile(r"^(#{2,3})\s+(.+?)\s*$")
H1_RE = re.compile(r"^#\s+.+?$")
FENCE_RE = re.compile(r"^\s*```")


@dataclass(frozen=True, slots=True)
class CorpusFile:
    metadata: dict[str, Any]
    sha256: str
    body: str


@dataclass(frozen=True, slots=True)
class Section:
    heading_line: str
    section_path: str
    body: str


@dataclass(frozen=True, slots=True)
class ChunkDraft:
    ordinal: int
    section_path: str
    content: str


def load_corpus_file(path: Path) -> CorpusFile:
    """Read a corpus file, validating its YAML frontmatter."""
    raw_bytes = path.read_bytes()
    text = raw_bytes.decode("utf-8")
    if not text.startswith("---\n"):
        raise ValueError(f"Missing YAML frontmatter in {path.name}")
    end = text.find("\n---", 4)
    if end == -1:
        raise ValueError(f"Unterminated YAML frontmatter in {path.name}")
    try:
        metadata = yaml.safe_load(text[4:end]) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML frontmatter in {path.name}") from exc
    if not isinstance(metadata, dict):
        raise ValueError(f"Invalid frontmatter in {path.name}")
    body_start = end + len("\n---")
    if body_start < len(text) and text[body_start] == "\n":
        body_start += 1
    return CorpusFile(
        metadata=dict(metadata),
        sha256=hashlib.sha256(raw_bytes).hexdigest(),
        body=text[body_start:],
    )


def split_sections(body: str, *, fallback_title: str) -> list[Section]:
    """Split a Markdown body on ``##``/``###`` headings, ignoring fenced code."""
    sections: list[Section] = []
    parent_line: str | None = None
    heading_line = f"## {fallback_title}"
    section_path = fallback_title
    buffer: list[str] = []
    in_fence = False

    def flush() -> None:
        text = "\n".join(buffer).strip()
        if text:
            sections.append(
                Section(heading_line=heading_line, section_path=section_path, body=text)
            )
        buffer.clear()

    for line in body.splitlines():
        if FENCE_RE.match(line):
            in_fence = not in_fence
        if not in_fence and H1_RE.match(line):
            continue
        if not in_fence:
            match = HEADING_RE.match(line)
            if match is not None:
                flush()
                stripped_heading = line.strip()
                if len(match.group(1)) == 2:
                    parent_line = stripped_heading
                    heading_line = stripped_heading
                elif parent_line is not None:
                    heading_line = f"{parent_line}\n{stripped_heading}"
                else:
                    heading_line = stripped_heading
                section_path = match.group(2).strip()
                continue
        buffer.append(line)
    flush()
    return sections


def split_long_text(text: str, *, max_chars: int, overlap_chars: int) -> list[str]:
    """Split text into overlapping windows, preferring whitespace boundaries."""
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if overlap_chars < 0:
        raise ValueError("overlap_chars must be non-negative")
    overlap = min(overlap_chars, max_chars - 1)
    if len(text) <= max_chars:
        stripped = text.strip()
        return [stripped] if stripped else []

    chunks: list[str] = []
    start = 0
    length = len(text)
    while start < length:
        end = min(length, start + max_chars)
        if end < length:
            boundary = text.rfind(" ", start + max_chars // 2, end)
            if boundary == -1:
                boundary = text.rfind("\n", start + max_chars // 2, end)
            if boundary > start:
                end = boundary
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= length:
            break
        next_start = max(start + 1, end - overlap)
        # Start the next window on a word boundary without losing the overlap.
        if next_start > 0 and not text[next_start - 1].isspace():
            space = text.find(" ", next_start, min(length, next_start + 40))
            if space != -1:
                next_start = space + 1
        start = next_start
    return chunks


def chunk_markdown(
    body: str,
    *,
    fallback_title: str,
    max_chars: int,
    overlap_chars: int,
) -> list[ChunkDraft]:
    """Build ordered chunks (heading included in content) for a document."""
    drafts: list[ChunkDraft] = []
    ordinal = 0
    for section in split_sections(body, fallback_title=fallback_title):
        pieces = split_long_text(
            section.body, max_chars=max_chars, overlap_chars=overlap_chars
        )
        for piece in pieces:
            content = f"{section.heading_line}\n\n{piece}"
            drafts.append(
                ChunkDraft(
                    ordinal=ordinal,
                    section_path=section.section_path,
                    content=content,
                )
            )
            ordinal += 1
    return drafts


def embeddable_text(document_title: str, section_path: str, content: str) -> str:
    """Text sent to the embedding model: title and section give context to a chunk."""
    return f"{document_title}\n{section_path}\n{content}"
