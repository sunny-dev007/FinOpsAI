"""
Export FinOps AI chat responses to leadership-ready PDF and PPTX files.

Files are written under ``response-dir/`` at the project root, named from the
user prompt plus a UTC timestamp.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from exporters.chat_report_design import (
    BRAND,
    hex_rgb,
    make_pdf_page_callbacks,
    pptx_add_branded_footer,
    pptx_add_branded_header,
    pptx_add_title_slide,
    register_pdf_fonts,
    render_chart_image,
)
from utils.logger import get_logger

log = get_logger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RESPONSE_DIR = PROJECT_ROOT / "response-dir"


def ensure_response_dir() -> Path:
    RESPONSE_DIR.mkdir(parents=True, exist_ok=True)
    return RESPONSE_DIR


def slugify_prompt(prompt: str, max_len: int = 55) -> str:
    text = (prompt or "").strip().lower()
    text = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE)
    text = re.sub(r"[\s_]+", "-", text).strip("-")
    if not text:
        text = "finops-report"
    return text[:max_len].rstrip("-") or "finops-report"


def build_filename(user_prompt: str, fmt: str, *, conversation: bool = False) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    slug = slugify_prompt(user_prompt)
    if conversation and not slug.endswith("-conversation"):
        slug = f"{slug}-conversation"
    ext = "pdf" if fmt == "pdf" else "pptx"
    return f"{slug}-{ts}.{ext}"


def resolve_export_path(filename: str) -> Path:
    """Resolve a safe path inside response-dir (no traversal)."""
    name = Path(filename).name
    if name != filename or ".." in name:
        raise ValueError("Invalid filename")
    base = ensure_response_dir().resolve()
    path = (base / name).resolve()
    if not str(path).startswith(str(base)):
        raise ValueError("Invalid filename")
    return path


def normalize_chart_segment(seg: dict[str, Any]) -> dict[str, Any]:
    chart_type = seg.get("chartType") or seg.get("type") or "bar"
    if chart_type == "chart":
        chart_type = "bar"
    data = seg.get("data") or []
    config = seg.get("config") or {}
    title = seg.get("title") or "Chart"

    if not data:
        return {
            "chartType": chart_type,
            "title": title,
            "data": [],
            "config": config,
            "valueKey": "value",
            "nameKey": "label",
        }

    first = data[0]
    keys = list(first.keys())
    value_key = config.get("valueKey")
    name_key = config.get("nameKey") or config.get("xKey")

    if not value_key or value_key not in first:
        bars = config.get("bars") or config.get("lines") or config.get("radars") or []
        if bars and bars[0] in first:
            value_key = bars[0]
        else:
            value_key = next(
                (k for k in keys if isinstance(first[k], (int, float))),
                next((k for k in keys if re.search(r"cost|value|amount|count|score", k, re.I)), "value"),
            )

    if not name_key or name_key not in first:
        name_key = next(
            (k for k in keys if isinstance(first[k], str)),
            next((k for k in keys if re.search(r"name|label|service|month|resource|group", k, re.I)), "label"),
        )

    normalized_rows = []
    for row in data:
        copy = dict(row)
        raw = copy.get(value_key)
        if isinstance(raw, str):
            try:
                copy[value_key] = float(re.sub(r"[^0-9.-]", "", raw) or "0")
            except ValueError:
                copy[value_key] = 0.0
        normalized_rows.append(copy)

    return {
        "chartType": chart_type,
        "title": title,
        "data": normalized_rows,
        "config": config,
        "valueKey": value_key,
        "nameKey": name_key,
    }


def _strip_inline_md(text: str) -> str:
    out = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    out = re.sub(r"\*([^*]+)\*", r"\1", out)
    out = re.sub(r"`([^`]+)`", r"\1", out)
    out = re.sub(r"^#+\s+", "", out)
    return out.strip()


def _is_horizontal_rule(line: str) -> bool:
    t = line.strip()
    return bool(re.match(r"^[-*_]{3,}\s*$", t))


def _is_table_row(line: str) -> bool:
    t = line.strip()
    return t.startswith("|") and "|" in t[1:]


def _is_table_sep(line: str) -> bool:
    t = line.strip().strip("|")
    if "-" not in t:
        return False
    return all(re.fullmatch(r"[\s\-:]+", cell.strip()) for cell in t.split("|"))


def _parse_table_row(line: str) -> list[str]:
    return [_strip_inline_md(c.strip()) for c in line.strip().strip("|").split("|")]


def parse_text_blocks(text: str) -> list[dict[str, Any]]:
    """Split markdown prose into export blocks (heading, paragraph, list, table)."""
    if not (text or "").strip():
        return []

    lines = text.replace("\r\n", "\n").split("\n")
    blocks: list[dict[str, Any]] = []
    i = 0

    while i < len(lines):
        raw = lines[i]
        trimmed = raw.strip()
        if not trimmed or _is_horizontal_rule(trimmed):
            i += 1
            continue

        if _is_table_row(trimmed) and i + 1 < len(lines) and _is_table_sep(lines[i + 1]):
            header = _parse_table_row(trimmed)
            i += 2
            rows: list[list[str]] = []
            while i < len(lines) and _is_table_row(lines[i].strip()):
                rows.append(_parse_table_row(lines[i]))
                i += 1
            blocks.append({"type": "table", "header": header, "rows": rows})
            continue

        if re.match(r"^#{1,3}\s+", trimmed):
            level = len(re.match(r"^(#+)", trimmed).group(1))  # type: ignore[union-attr]
            blocks.append(
                {
                    "type": "heading",
                    "level": level,
                    "text": _strip_inline_md(re.sub(r"^#+\s+", "", trimmed)),
                }
            )
            i += 1
            continue

        if re.match(r"^[-*•]\s+", trimmed):
            items = []
            while i < len(lines) and re.match(r"^[-*•]\s+", lines[i].strip()):
                items.append(_strip_inline_md(re.sub(r"^[-*•]\s+", "", lines[i].strip())))
                i += 1
            blocks.append({"type": "list", "items": items})
            continue

        if re.match(r"^\d+\.\s+", trimmed):
            items = []
            while i < len(lines) and re.match(r"^\d+\.\s+", lines[i].strip()):
                items.append(_strip_inline_md(re.sub(r"^\d+\.\s+", "", lines[i].strip())))
                i += 1
            blocks.append({"type": "list", "items": items, "ordered": True})
            continue

        para_lines = [trimmed]
        i += 1
        while i < len(lines):
            nxt = lines[i].strip()
            if (
                not nxt
                or _is_horizontal_rule(nxt)
                or _is_table_row(nxt)
                or re.match(r"^#{1,3}\s+", nxt)
                or re.match(r"^[-*•]\s+", nxt)
                or re.match(r"^\d+\.\s+", nxt)
            ):
                break
            para_lines.append(nxt)
            i += 1
        blocks.append({"type": "paragraph", "text": _strip_inline_md(" ".join(para_lines))})

    return blocks


def prepare_segments(segments: list[dict[str, Any]] | None, raw_text: str | None = None) -> list[dict[str, Any]]:
    """Normalize segment list for export."""
    out: list[dict[str, Any]] = []
    for seg in segments or []:
        st = seg.get("type")
        if st == "text" and seg.get("content"):
            out.append({"type": "text", "blocks": parse_text_blocks(seg["content"])})
        elif st == "kpi" and seg.get("data"):
            out.append({"type": "kpi", "data": seg["data"]})
        elif st == "chart":
            out.append({"type": "chart", **normalize_chart_segment(seg)})
    if not out and raw_text:
        out.append({"type": "text", "blocks": parse_text_blocks(raw_text)})
    return out


def prepare_conversation_segments(turns: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """
    Merge user/assistant turns into one export segment list.

    Returns (cover_prompt, combined_segments) where cover_prompt is the first
    user question (used for filename and cover subtitle).
    """
    if not turns:
        raise ValueError("No conversation turns to export")

    combined: list[dict[str, Any]] = []
    first_prompt = ""
    exchange = 0

    for turn in turns:
        prompt = (turn.get("user_prompt") or turn.get("prompt") or "").strip()
        turn_segments = prepare_segments(
            turn.get("segments"),
            turn.get("raw_text") or turn.get("rawText"),
        )
        if not prompt and not turn_segments:
            continue

        exchange += 1
        if not first_prompt and prompt:
            first_prompt = prompt

        qa_blocks: list[dict[str, Any]] = [
            {"type": "heading", "level": 2, "text": f"Exchange {exchange}"},
        ]
        if prompt:
            qa_blocks.append({"type": "heading", "level": 3, "text": prompt})
        combined.append({"type": "text", "blocks": qa_blocks})
        combined.extend(turn_segments)

    if not combined:
        raise ValueError("Nothing to export — the conversation is empty.")

    return first_prompt or "FinOps conversation", combined


def export_chat_response(
    *,
    user_prompt: str,
    segments: list[dict[str, Any]] | None,
    raw_text: str | None = None,
    fmt: str,
    provider: str | None = None,
) -> dict[str, Any]:
    fmt = (fmt or "").lower().strip()
    if fmt not in ("pdf", "pptx"):
        raise ValueError("format must be 'pdf' or 'pptx'")

    prepared = prepare_segments(segments, raw_text)
    if not prepared:
        raise ValueError("Nothing to export — the assistant response is empty.")

    filename = build_filename(user_prompt, fmt)
    path = ensure_response_dir() / filename
    meta = {
        "user_prompt": user_prompt,
        "provider": provider or "unknown",
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }

    if fmt == "pptx":
        _write_pptx(path, user_prompt, prepared, meta)
    else:
        _write_pdf(path, user_prompt, prepared, meta)

    log.info("chat_export.saved", format=fmt, path=str(path), prompt=slugify_prompt(user_prompt))
    return {
        "success": True,
        "format": fmt,
        "filename": filename,
        "path": str(path),
        "relative_path": f"response-dir/{filename}",
    }


def export_chat_conversation(
    *,
    turns: list[dict[str, Any]],
    fmt: str,
    provider: str | None = None,
) -> dict[str, Any]:
    """Export an entire chat tab (all Q&A exchanges) as one PDF or PPTX."""
    fmt = (fmt or "").lower().strip()
    if fmt not in ("pdf", "pptx"):
        raise ValueError("format must be 'pdf' or 'pptx'")

    cover_prompt, prepared = prepare_conversation_segments(turns)
    exchange_count = sum(
        1
        for t in turns
        if (t.get("user_prompt") or t.get("prompt") or "").strip()
        or prepare_segments(t.get("segments"), t.get("raw_text") or t.get("rawText"))
    )

    filename = build_filename(cover_prompt, fmt, conversation=True)
    path = ensure_response_dir() / filename
    meta = {
        "user_prompt": cover_prompt,
        "provider": provider or "unknown",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "conversation": True,
        "turn_count": exchange_count,
    }

    if fmt == "pptx":
        _write_pptx(path, cover_prompt, prepared, meta)
    else:
        _write_pdf(path, cover_prompt, prepared, meta)

    log.info(
        "chat_export.conversation_saved",
        format=fmt,
        path=str(path),
        turns=exchange_count,
    )
    return {
        "success": True,
        "format": fmt,
        "filename": filename,
        "path": str(path),
        "relative_path": f"response-dir/{filename}",
        "turn_count": exchange_count,
    }


def _chunk_blocks_for_slides(blocks: list[dict[str, Any]], max_blocks: int = 7) -> list[list[dict[str, Any]]]:
    """Split prose blocks across slides to reduce empty space."""
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []

    for block in blocks:
        if block.get("type") == "table":
            if current:
                chunks.append(current)
                current = []
            chunks.append([block])
            continue

        if block.get("type") == "heading" and current and len(current) >= 3:
            chunks.append(current)
            current = [block]
            continue

        current.append(block)
        if len(current) >= max_blocks:
            chunks.append(current)
            current = []

    if current:
        chunks.append(current)
    return chunks or [[]]


# ── PPTX ──────────────────────────────────────────────────────────────────────


class _PptxBuilder:
    def __init__(self, prs, user_prompt: str, meta: dict[str, Any]):
        from pptx import Presentation

        self.prs: Presentation = prs
        self.user_prompt = user_prompt
        self.meta = meta
        self.page_num = 1

    def _next_slide(self, subtitle: str = "") -> Any:
        slide = self.prs.slides.add_slide(self.prs.slide_layouts[6])
        self.page_num += 1
        pptx_add_branded_header(slide, self.prs, subtitle or self.user_prompt)
        pptx_add_branded_footer(slide, self.prs, self.page_num, self.meta["generated_at"])
        return slide


def _write_pptx(path: Path, user_prompt: str, segments: list[dict[str, Any]], meta: dict[str, Any]) -> None:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    pptx_add_title_slide(prs, user_prompt, meta)
    builder = _PptxBuilder(prs, user_prompt, meta)
    builder.page_num = 1

    for seg in segments:
        if seg["type"] == "text":
            blocks = seg.get("blocks") or []
            for chunk in _chunk_blocks_for_slides(blocks):
                if not chunk:
                    continue
                if chunk[0].get("type") == "table":
                    _pptx_add_table_slide(builder, chunk[0].get("header") or [], chunk[0].get("rows") or [])
                else:
                    _pptx_render_prose_slide(builder, chunk)
        elif seg["type"] == "kpi":
            _pptx_add_kpi_slide(builder, seg.get("data") or [])
        elif seg["type"] == "chart":
            _pptx_add_chart_slide(builder, seg)

    prs.save(str(path))


def _pptx_render_prose_slide(builder: _PptxBuilder, blocks: list[dict[str, Any]]) -> None:
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor

    slide = builder._next_slide()
    box = slide.shapes.add_textbox(Inches(0.55), Inches(0.75), Inches(12.2), Inches(6.1))
    tf = box.text_frame
    tf.word_wrap = True
    first = True

    for block in blocks:
        btype = block.get("type")
        if btype == "heading":
            p = tf.paragraphs[0] if first else tf.add_paragraph()
            first = False
            if not first and tf.paragraphs[0].text:
                p.space_before = Pt(10)
            p.text = block.get("text", "")
            lvl = int(block.get("level", 2))
            p.font.size = Pt(22 if lvl == 1 else 18 if lvl == 2 else 15)
            p.font.bold = True
            p.font.color.rgb = RGBColor(*hex_rgb(BRAND["text"]))
        elif btype == "paragraph":
            p = tf.paragraphs[0] if first else tf.add_paragraph()
            first = False
            p.text = block.get("text", "")
            p.font.size = Pt(13)
            p.font.color.rgb = RGBColor(*hex_rgb(BRAND["text_muted"]))
            p.space_after = Pt(6)
        elif btype == "list":
            for idx, item in enumerate(block.get("items") or []):
                p = tf.paragraphs[0] if first else tf.add_paragraph()
                first = False
                prefix = f"{idx + 1}. " if block.get("ordered") else "• "
                p.text = prefix + item
                p.font.size = Pt(12)
                p.font.color.rgb = RGBColor(*hex_rgb(BRAND["text_muted"]))
                p.level = 0
                p.space_after = Pt(4)


def _pptx_add_table_slide(builder: _PptxBuilder, header: list[str], rows: list[list[str]]) -> None:
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt

    if not header:
        return

    slide = builder._next_slide("Data Summary")
    title = slide.shapes.add_textbox(Inches(0.55), Inches(0.72), Inches(12), Inches(0.45))
    title.text_frame.text = "Detailed Breakdown"
    title.text_frame.paragraphs[0].font.size = Pt(18)
    title.text_frame.paragraphs[0].font.bold = True

    cols = len(header)
    max_rows = min(len(rows), 14)
    table_rows = 1 + max_rows
    row_h = min(0.38, 5.8 / max(table_rows, 1))
    shape = slide.shapes.add_table(
        table_rows, cols, Inches(0.55), Inches(1.25), Inches(12.2), Inches(row_h * table_rows)
    )
    table = shape.table

    r, g, b = hex_rgb(BRAND["primary"])
    for c, val in enumerate(header):
        cell = table.cell(0, c)
        cell.text = val
        cell.fill.solid()
        cell.fill.fore_color.rgb = RGBColor(r, g, b)
        para = cell.text_frame.paragraphs[0]
        para.font.bold = True
        para.font.size = Pt(10)
        para.font.color.rgb = RGBColor(255, 255, 255)

    for r_idx, row in enumerate(rows[:max_rows], start=1):
        for c in range(cols):
            cell = table.cell(r_idx, c)
            cell.text = row[c] if c < len(row) else ""
            para = cell.text_frame.paragraphs[0]
            para.font.size = Pt(9)
            if r_idx % 2 == 0:
                cell.fill.solid()
                cell.fill.fore_color.rgb = RGBColor(*hex_rgb(BRAND["surface"]))


def _pptx_add_kpi_slide(builder: _PptxBuilder, kpis: list[dict[str, Any]]) -> None:
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches, Pt

    if not kpis:
        return

    slide = builder._next_slide("Key Metrics")
    title = slide.shapes.add_textbox(Inches(0.55), Inches(0.72), Inches(12), Inches(0.45))
    title.text_frame.text = "Executive Summary — Key Metrics"
    title.text_frame.paragraphs[0].font.size = Pt(20)
    title.text_frame.paragraphs[0].font.bold = True

    count = min(len(kpis), 4)
    card_w = 12.0 / count
    r, g, b = hex_rgb(BRAND["primary"])

    for i, kpi in enumerate(kpis[:4]):
        left = 0.55 + i * card_w
        rect = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE, Inches(left), Inches(1.35), Inches(card_w - 0.15), Inches(2.2)
        )
        rect.fill.solid()
        rect.fill.fore_color.rgb = RGBColor(*hex_rgb(BRAND["surface"]))
        rect.line.color.rgb = RGBColor(*hex_rgb(BRAND["border"]))

        accent = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE, Inches(left), Inches(1.35), Inches(card_w - 0.15), Inches(0.08)
        )
        accent.fill.solid()
        accent.fill.fore_color.rgb = RGBColor(r, g, b)
        accent.line.fill.background()

        card = slide.shapes.add_textbox(
            Inches(left + 0.12), Inches(1.55), Inches(card_w - 0.35), Inches(1.85)
        )
        tf = card.text_frame
        tf.word_wrap = True
        tf.text = str(kpi.get("label", ""))
        tf.paragraphs[0].font.size = Pt(11)
        tf.paragraphs[0].font.color.rgb = RGBColor(*hex_rgb(BRAND["text_muted"]))

        p_val = tf.add_paragraph()
        p_val.text = str(kpi.get("value", ""))
        p_val.font.size = Pt(26)
        p_val.font.bold = True
        p_val.font.color.rgb = RGBColor(*hex_rgb(BRAND["text"]))

        if kpi.get("delta"):
            p_d = tf.add_paragraph()
            p_d.text = str(kpi["delta"])
            p_d.font.size = Pt(11)
            delta_str = str(kpi["delta"])
            p_d.font.color.rgb = (
                RGBColor(239, 68, 68)
                if delta_str.startswith("+")
                else RGBColor(16, 185, 129)
            )


def _pptx_add_chart_slide(builder: _PptxBuilder, chart: dict[str, Any]) -> None:
    from pptx.util import Inches

    img_buf = render_chart_image(chart)
    if not img_buf:
        return

    slide = builder._next_slide(chart.get("title") or "Analysis")
    slide.shapes.add_picture(img_buf, Inches(0.55), Inches(0.85), width=Inches(12.2))


# ── PDF ───────────────────────────────────────────────────────────────────────


def _write_pdf(path: Path, user_prompt: str, segments: list[dict[str, Any]], meta: dict[str, Any]) -> None:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import (
        Image,
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    font_reg, font_bold = register_pdf_fonts()
    on_first, on_later = make_pdf_page_callbacks(
        user_prompt=user_prompt,
        generated_at=meta["generated_at"],
    )

    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        rightMargin=0.65 * inch,
        leftMargin=0.65 * inch,
        topMargin=0.85 * inch,
        bottomMargin=0.65 * inch,
        title=BRAND["report_title"],
    )

    cover_title = ParagraphStyle(
        "CoverTitle",
        fontName=font_bold,
        fontSize=26,
        leading=32,
        textColor=colors.HexColor(BRAND["text"]),
        alignment=TA_CENTER,
        spaceAfter=14,
    )
    cover_sub = ParagraphStyle(
        "CoverSub",
        fontName=font_reg,
        fontSize=14,
        leading=20,
        textColor=colors.HexColor(BRAND["primary"]),
        alignment=TA_CENTER,
        spaceAfter=10,
    )
    cover_co = ParagraphStyle(
        "CoverCo",
        fontName=font_bold,
        fontSize=13,
        leading=18,
        textColor=colors.HexColor(BRAND["primary"]),
        alignment=TA_CENTER,
        spaceAfter=4,
    )
    cover_tag = ParagraphStyle(
        "CoverTag",
        fontName=font_reg,
        fontSize=11,
        leading=14,
        textColor=colors.HexColor(BRAND["text_muted"]),
        alignment=TA_CENTER,
        spaceAfter=24,
    )
    cover_meta = ParagraphStyle(
        "CoverMeta",
        fontName=font_reg,
        fontSize=10,
        leading=14,
        textColor=colors.HexColor(BRAND["text_muted"]),
        alignment=TA_CENTER,
    )
    h1 = ParagraphStyle(
        "H1",
        fontName=font_bold,
        fontSize=16,
        leading=20,
        textColor=colors.HexColor(BRAND["text"]),
        spaceBefore=14,
        spaceAfter=8,
    )
    h2 = ParagraphStyle(
        "H2",
        fontName=font_bold,
        fontSize=13,
        leading=17,
        textColor=colors.HexColor(BRAND["primary_dark"]),
        spaceBefore=10,
        spaceAfter=6,
    )
    body = ParagraphStyle(
        "Body",
        fontName=font_reg,
        fontSize=10,
        leading=15,
        textColor=colors.HexColor(BRAND["text_muted"]),
        spaceAfter=6,
    )
    bullet = ParagraphStyle(
        "Bullet",
        fontName=font_reg,
        fontSize=10,
        leading=14,
        textColor=colors.HexColor(BRAND["text_muted"]),
        leftIndent=14,
        spaceAfter=3,
    )

    story: list[Any] = []
    story.append(Spacer(1, 1.1 * inch))
    story.append(Paragraph(_escape_xml(BRAND["company"]), cover_co))
    story.append(Paragraph(_escape_xml(BRAND["tagline"]), cover_tag))
    story.append(Paragraph(_escape_xml(BRAND["report_title"]), cover_title))
    if meta.get("conversation"):
        count = int(meta.get("turn_count") or 0)
        label = f"Full conversation · {count} exchange{'s' if count != 1 else ''}"
        story.append(Paragraph(_escape_xml(label), cover_tag))
    story.append(Paragraph(_escape_xml(user_prompt), cover_sub))
    story.append(Spacer(1, 0.35 * inch))
    story.append(
        Paragraph(
            _escape_xml(
                f"Prepared for Executive Leadership<br/>"
                f"Generated {meta['generated_at'][:19]} UTC · Provider: {meta['provider']}"
            ),
            cover_meta,
        )
    )
    story.append(PageBreak())

    for seg in segments:
        if seg["type"] == "text":
            for block in seg.get("blocks") or []:
                story.extend(_pdf_block_flowables(block, h1, h2, body, bullet, font_bold, font_reg))
        elif seg["type"] == "kpi":
            story.extend(_pdf_kpi_flowables(seg.get("data") or [], h2, body, font_bold, font_reg))
        elif seg["type"] == "chart":
            img = render_chart_image(seg)
            if img:
                story.append(Spacer(1, 0.12 * inch))
                aspect = 10 / 5.5
                story.append(Image(img, width=6.8 * inch, height=6.8 / aspect * inch))
                story.append(Spacer(1, 0.15 * inch))

    doc.build(story, onFirstPage=on_first, onLaterPages=on_later)


def _escape_xml(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _pdf_block_flowables(
    block: dict[str, Any],
    h1,
    h2,
    body,
    bullet,
    font_bold: str,
    font_reg: str,
) -> list[Any]:
    from reportlab.lib import colors
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    out: list[Any] = []
    btype = block.get("type")

    if btype == "heading":
        lvl = int(block.get("level", 2))
        style = h1 if lvl == 1 else h2
        out.append(Paragraph(_escape_xml(block.get("text", "")), style))
    elif btype == "paragraph":
        text = block.get("text", "")
        if text:
            out.append(Paragraph(_escape_xml(text), body))
    elif btype == "list":
        for idx, item in enumerate(block.get("items") or []):
            prefix = f"{idx + 1}. " if block.get("ordered") else "• "
            out.append(Paragraph(_escape_xml(prefix + item), bullet))
    elif btype == "table":
        header = block.get("header") or []
        rows = block.get("rows") or []
        if header:
            out.append(Spacer(1, 0.08 * inch))
            data = [[Paragraph(_escape_xml(c), body) for c in header]]
            for row in rows:
                data.append([Paragraph(_escape_xml(row[c] if c < len(row) else ""), body) for c in range(len(header))])
            col_count = len(header)
            avail = 6.8 * inch
            col_w = avail / col_count
            table = Table(data, colWidths=[col_w] * col_count, repeatRows=1)
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(BRAND["primary"])),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("FONTNAME", (0, 0), (-1, 0), font_bold),
                        ("FONTNAME", (0, 1), (-1, -1), font_reg),
                        ("FONTSIZE", (0, 0), (-1, -1), 9),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor(BRAND["border"])),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(BRAND["surface"])]),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("TOPPADDING", (0, 0), (-1, -1), 7),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                        ("LEFTPADDING", (0, 0), (-1, -1), 6),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ]
                )
            )
            out.append(table)
            out.append(Spacer(1, 0.12 * inch))
    return out


def _pdf_kpi_flowables(kpis: list[dict[str, Any]], h2, body, font_bold: str, font_reg: str) -> list[Any]:
    from reportlab.lib import colors
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    if not kpis:
        return []

    out: list[Any] = [
        Paragraph("Executive Summary — Key Metrics", h2),
        Spacer(1, 0.06 * inch),
    ]
    cells = []
    for k in kpis[:4]:
        cell_html = (
            f"<font name='{font_reg}' size='9' color='{BRAND['text_muted']}'>"
            f"{_escape_xml(k.get('label', ''))}</font><br/>"
            f"<font name='{font_bold}' size='16' color='{BRAND['text']}'>"
            f"{_escape_xml(k.get('value', ''))}</font>"
        )
        if k.get("delta"):
            cell_html += (
                f"<br/><font name='{font_reg}' size='8'>{_escape_xml(k['delta'])}</font>"
            )
        cells.append(Paragraph(cell_html, body))

    col_w = 6.8 * inch / len(cells)
    table = Table([cells], colWidths=[col_w] * len(cells))
    table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor(BRAND["border"])),
                ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor(BRAND["border"])),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(BRAND["surface"])),
                ("LINEABOVE", (0, 0), (-1, 0), 2, colors.HexColor(BRAND["primary"])),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    out.append(table)
    out.append(Spacer(1, 0.15 * inch))
    return out
