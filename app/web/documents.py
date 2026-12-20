"""Safe, dependency-free rendering of corpus Markdown for citation links."""

from __future__ import annotations

import html
import re
import unicodedata
from pathlib import Path
from urllib.parse import quote

from markupsafe import Markup

PROJECT_ROOT = Path(__file__).resolve().parents[2]
HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
BULLET_RE = re.compile(r"^\s*[-*+]\s+(.+)$")
ORDERED_RE = re.compile(r"^\s*\d+\.\s+(.+)$")
FENCE_RE = re.compile(r"^\s*```")
TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")


def slugify(value: str) -> str:
    """Build a stable HTML anchor id from a French section heading."""
    cleaned = re.sub(r"[*_`]", "", value)
    normalized = unicodedata.normalize("NFKD", cleaned)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    return slug or "section"


def citation_href(document_id: str, section: str) -> str:
    return f"/ui/documents/{quote(document_id, safe='')}#{slugify(section)}"


def _inline(text: str) -> str:
    escaped = html.escape(text, quote=True)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"`(.+?)`", r"<code>\1</code>", escaped)
    return escaped


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip().strip("|")
    return [cell.strip() for cell in stripped.split("|")]


def render_markdown(body: str) -> Markup:
    """Render the small Markdown subset used by the corpus, escaping all HTML."""
    lines = body.splitlines()
    parts: list[str] = []
    paragraph: list[str] = []
    list_items: list[tuple[str, str]] = []
    table_rows: list[list[str]] = []
    in_code = False
    code_lines: list[str] = []
    heading_counts: dict[str, int] = {}

    def flush_paragraph() -> None:
        if paragraph:
            text = " ".join(item.strip() for item in paragraph).strip()
            if text:
                parts.append(f"<p>{_inline(text)}</p>")
            paragraph.clear()

    def flush_list() -> None:
        if not list_items:
            return
        list_type = list_items[0][0]
        tag = "ol" if list_type == "ol" else "ul"
        items = "".join(f"<li>{_inline(text)}</li>" for _, text in list_items)
        parts.append(f"<{tag}>{items}</{tag}>")
        list_items.clear()

    def flush_table() -> None:
        if not table_rows:
            return
        rows = list(table_rows)
        table_rows.clear()
        if len(rows) == 1:
            parts.append(
                "<p>" + " ".join(_inline(" | ".join(rows[0]))) + "</p>"
            )
            return
        header = rows[0]
        data_rows = rows[1:]
        head_cells = "".join(f"<th>{_inline(cell)}</th>" for cell in header)
        body_html = "".join(
            "<tr>" + "".join(f"<td>{_inline(cell)}</td>" for cell in row) + "</tr>"
            for row in data_rows
        )
        parts.append(
            f'<div class="table-scroll"><table><thead><tr>{head_cells}</tr></thead>'
            f"<tbody>{body_html}</tbody></table></div>"
        )

    def flush_all() -> None:
        flush_paragraph()
        flush_list()
        flush_table()

    for raw_line in lines:
        if FENCE_RE.match(raw_line):
            if in_code:
                escaped_code = html.escape("\n".join(code_lines), quote=True)
                parts.append(f"<pre><code>{escaped_code}</code></pre>")
                code_lines.clear()
                in_code = False
            else:
                flush_all()
                in_code = True
            continue
        if in_code:
            code_lines.append(raw_line)
            continue

        heading = HEADING_RE.match(raw_line)
        if heading is not None:
            flush_all()
            level = len(heading.group(1))
            title = heading.group(2).strip()
            if level == 1:
                continue
            base_slug = slugify(title)
            count = heading_counts.get(base_slug, 0) + 1
            heading_counts[base_slug] = count
            anchor = base_slug if count == 1 else f"{base_slug}-{count}"
            tag = f"h{level + 1}"
            parts.append(f'<{tag} id="{anchor}">{_inline(title)}</{tag}>')
            continue

        stripped = raw_line.strip()
        if not stripped:
            flush_all()
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            flush_paragraph()
            flush_list()
            if TABLE_SEPARATOR_RE.match(stripped):
                continue
            table_rows.append(_split_table_row(stripped))
            continue
        flush_table()
        bullet = BULLET_RE.match(raw_line)
        if bullet is not None:
            flush_paragraph()
            if list_items and list_items[0][0] != "ul":
                flush_list()
            list_items.append(("ul", bullet.group(1).strip()))
            continue
        ordered = ORDERED_RE.match(raw_line)
        if ordered is not None:
            flush_paragraph()
            if list_items and list_items[0][0] != "ol":
                flush_list()
            list_items.append(("ol", ordered.group(1).strip()))
            continue
        if stripped.startswith(">"):
            flush_all()
            parts.append(
                f"<blockquote>{_inline(stripped.lstrip('> ').strip())}</blockquote>"
            )
            continue
        flush_list()
        paragraph.append(stripped)

    if in_code:
        escaped_code = html.escape("\n".join(code_lines), quote=True)
        parts.append(f"<pre><code>{escaped_code}</code></pre>")
    flush_all()
    # Every textual fragment was escaped with html.escape before being wrapped.
    return Markup("\n".join(parts))  # noqa: S704
