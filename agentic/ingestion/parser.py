"""
Document parsers for Markdown + JSON scan reports.

Design contract:
    • Pure functions — no I/O, no Qdrant, no embeddings here.
    • Return a list[ParsedSection] — uniform shape for both formats.
    • Preserve every byte of the original under `section.text` so we can audit
      retrieval results back to source.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

# ── Public dataclass ─────────────────────────────────────────────────────────

@dataclass
class ParsedSection:
    """A logical section of a scan report awaiting chunking + embedding."""
    text: str
    title: str
    # Hierarchical path through headers (MD) or keys (JSON) — used for metadata
    breadcrumbs: list[str] = field(default_factory=list)
    # Free-form metadata tags inferred at parse time (extended in enricher.py)
    tags: dict[str, Any] = field(default_factory=dict)

    @property
    def heading_level(self) -> int:
        return len(self.breadcrumbs)


# ── Markdown parser ──────────────────────────────────────────────────────────

# Matches "## Heading text" (capture both level + text). Excludes setext (===).
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)

def parse_markdown(text: str) -> list[ParsedSection]:
    """
    Split Markdown into ParsedSection objects, one per heading.

    A section's body spans from its heading up to (but excluding) the next
    heading of the same or higher level. Children retain their own sections
    so the chunker can decide whether to keep them grouped or split further.

    Front-matter or text BEFORE the first heading becomes a synthetic
    "Preamble" section so we never lose data.
    """
    if not text or not text.strip():
        return []

    matches = list(_MD_HEADING_RE.finditer(text))
    sections: list[ParsedSection] = []

    # Preamble (before first heading)
    if matches and matches[0].start() > 0:
        preamble = text[: matches[0].start()].strip()
        if preamble:
            sections.append(
                ParsedSection(
                    text=preamble,
                    title="Preamble",
                    breadcrumbs=["Preamble"],
                    tags={"section_type": "preamble"},
                )
            )
    elif not matches:
        # Document has zero headings — treat the whole thing as one section
        return [
            ParsedSection(
                text=text.strip(),
                title="Document",
                breadcrumbs=["Document"],
                tags={"section_type": "document"},
            )
        ]

    breadcrumb_stack: list[str] = []
    last_level = 0

    for i, m in enumerate(matches):
        level = len(m.group(1))
        title = m.group(2).strip()
        body_start = m.end()
        body_end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[body_start:body_end].strip()

        # Maintain breadcrumb stack
        while breadcrumb_stack and last_level >= level:
            breadcrumb_stack.pop()
            last_level -= 1
        breadcrumb_stack.append(title)
        last_level = level

        full_text = f"{m.group(0)}\n\n{body}".strip()
        sections.append(
            ParsedSection(
                text=full_text,
                title=title,
                breadcrumbs=list(breadcrumb_stack),
                tags={
                    "section_type": "markdown_heading",
                    "heading_level": level,
                },
            )
        )

    return sections


# ── JSON parser ──────────────────────────────────────────────────────────────

# Top-level keys we treat as their own logical sections (when present)
_JSON_TOP_KEYS = (
    "meta",
    "summary",
    "signals",
    "inventory",
    "resource_groups",
    "costs",
    "metrics_sample",
    "analysis",
)

def parse_json(data: dict | list | str) -> list[ParsedSection]:
    """
    Convert a scan-report JSON dict into sections.

    Behaviour:
      • A `dict` whose top-level keys match `_JSON_TOP_KEYS` is sliced per key.
      • Lists are split into ParsedSection per element (with index in breadcrumbs).
      • Anything else collapses to a single "Document" section.
      • Strings are accepted and parsed via json.loads (raises on invalid).
    """
    if isinstance(data, str):
        data = json.loads(data)

    if isinstance(data, dict):
        # Slice by recognised top-level keys; everything else clusters into "other"
        sections: list[ParsedSection] = []
        other: dict[str, Any] = {}
        for key, value in data.items():
            if key in _JSON_TOP_KEYS:
                sections.extend(_section_from_json_value(key, value, [key]))
            else:
                other[key] = value
        if other:
            sections.append(
                ParsedSection(
                    text=json.dumps(other, indent=2, default=str),
                    title="other",
                    breadcrumbs=["other"],
                    tags={"section_type": "json_other"},
                )
            )
        return sections

    if isinstance(data, list):
        return [
            ParsedSection(
                text=json.dumps(item, indent=2, default=str),
                title=f"item_{i}",
                breadcrumbs=[f"item_{i}"],
                tags={"section_type": "json_list_item", "index": i},
            )
            for i, item in enumerate(data)
        ]

    return [
        ParsedSection(
            text=json.dumps(data, default=str),
            title="Document",
            breadcrumbs=["Document"],
            tags={"section_type": "json_scalar"},
        )
    ]


def _section_from_json_value(
    key: str, value: Any, breadcrumbs: list[str]
) -> list[ParsedSection]:
    """Convert one (key, value) pair into one or more sections."""
    # Lists of dicts (signals, inventory, costs, …) → one section per element
    if isinstance(value, list):
        if not value:
            return []
        # Small lists become a single block; large lists split per element
        if len(value) <= 12:
            return [
                ParsedSection(
                    text=json.dumps({key: value}, indent=2, default=str),
                    title=key,
                    breadcrumbs=breadcrumbs,
                    tags={"section_type": "json_list", "count": len(value)},
                )
            ]
        out = []
        for i, item in enumerate(value):
            out.append(
                ParsedSection(
                    text=json.dumps(item, indent=2, default=str),
                    title=f"{key}[{i}]",
                    breadcrumbs=breadcrumbs + [f"[{i}]"],
                    tags={
                        "section_type": "json_list_item",
                        "parent_key": key,
                        "index": i,
                    },
                )
            )
        return out

    # Nested dict — emit as one section (chunker may split further if too big)
    if isinstance(value, dict):
        return [
            ParsedSection(
                text=json.dumps({key: value}, indent=2, default=str),
                title=key,
                breadcrumbs=breadcrumbs,
                tags={"section_type": "json_object"},
            )
        ]

    # Scalar — small section
    return [
        ParsedSection(
            text=f"{key}: {value}",
            title=key,
            breadcrumbs=breadcrumbs,
            tags={"section_type": "json_scalar"},
        )
    ]
