"""
Executive report design system for FinOps chat PDF/PPTX exports.

Branding, typography (Unicode/INR), chart rendering, and slide/page chrome.
"""

from __future__ import annotations

import io
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

# ── Brand palette (Nitor / Ascendion executive style) ───────────────────────

BRAND = {
    "company": "Nitor Infotech",
    "tagline": "An Ascendion Company",
    "report_title": "Azure FinOps Intelligence Report",
    "confidential": "Confidential — For Leadership Review",
    "primary": "#0066CC",
    "primary_dark": "#004C99",
    "accent": "#00A3E0",
    "text": "#1A2332",
    "text_muted": "#5A6578",
    "border": "#D8DEE8",
    "surface": "#F4F7FB",
    "white": "#FFFFFF",
}

CHART_COLORS = [
    "#0066CC",
    "#00A3E0",
    "#10B981",
    "#8B5CF6",
    "#F59E0B",
    "#EF4444",
    "#06B6D4",
    "#6366F1",
    "#EC4899",
    "#14B8A6",
]

PDF_FONT_REGULAR = "FinOpsSans"
PDF_FONT_BOLD = "FinOpsSans-Bold"


@lru_cache(maxsize=1)
def _dejavu_font_paths() -> tuple[str, str]:
    import matplotlib

    ttf_dir = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
    regular = ttf_dir / "DejaVuSans.ttf"
    bold = ttf_dir / "DejaVuSans-Bold.ttf"
    if not regular.is_file() or not bold.is_file():
        raise FileNotFoundError("DejaVu Sans fonts not found for PDF export")
    return str(regular), str(bold)


def register_pdf_fonts() -> tuple[str, str]:
    """Register Unicode-capable fonts with ReportLab (INR symbol, etc.)."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    regular_path, bold_path = _dejavu_font_paths()
    if PDF_FONT_REGULAR not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(PDF_FONT_REGULAR, regular_path))
    if PDF_FONT_BOLD not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(PDF_FONT_BOLD, bold_path))
    return PDF_FONT_REGULAR, PDF_FONT_BOLD


def hex_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def format_compact_number(value: float) -> str:
    abs_v = abs(value)
    if abs_v >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if abs_v >= 1_000:
        return f"{value / 1_000:.1f}K"
    if abs_v >= 100:
        return f"{value:,.0f}"
    return f"{value:,.2f}"


def prepare_chart_display_data(
    data: list[dict[str, Any]],
    value_key: str,
    name_key: str,
    *,
    top_n: int = 10,
) -> list[dict[str, Any]]:
    """Keep top N rows; roll remainder into an 'Other' bucket for readable charts."""
    if not data or len(data) <= top_n:
        return list(data)

    sorted_rows = sorted(
        data,
        key=lambda r: float(r.get(value_key, 0) or 0),
        reverse=True,
    )
    top = sorted_rows[:top_n]
    other_sum = sum(float(r.get(value_key, 0) or 0) for r in sorted_rows[top_n:])
    if other_sum > 0:
        top.append({name_key: f"Other ({len(sorted_rows) - top_n} groups)", value_key: other_sum})
    return top


def truncate_label(label: str, max_len: int = 28) -> str:
    text = str(label or "").strip()
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


def render_chart_image(chart: dict[str, Any]) -> io.BytesIO | None:
    """Render a polished, non-overlapping chart as PNG bytes."""
    import os

    os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    data = chart.get("data") or []
    if not data:
        return None

    chart_type = chart.get("chartType", "bar")
    value_key = chart.get("valueKey", "value")
    name_key = chart.get("nameKey", "label")
    title = chart.get("title") or "Chart"

    display_data = prepare_chart_display_data(data, value_key, name_key)
    labels = [truncate_label(str(row.get(name_key, ""))) for row in display_data]
    values = [float(row.get(value_key, 0) or 0) for row in display_data]
    colors_list = CHART_COLORS[: len(values)]

    use_horizontal = chart_type in ("bar", "column") and (
        len(labels) >= 5 or any(len(str(l)) > 12 for l in labels)
    )

    if chart_type == "pie" or (chart_type == "bar" and len(labels) <= 4 and not use_horizontal):
        if chart_type != "pie":
            chart_type = "pie" if len(labels) <= 6 else "bar"

    if use_horizontal or (chart_type == "bar" and len(labels) >= 5):
        fig_h = max(4.0, 0.42 * len(labels) + 1.2)
        fig, ax = plt.subplots(figsize=(10, fig_h), facecolor="white")
        y_pos = np.arange(len(labels))
        bars = ax.barh(y_pos, values, color=colors_list, height=0.65, edgecolor="white", linewidth=0.5)
        ax.set_yticks(y_pos)
        ax.set_yticklabels(labels, fontsize=10)
        ax.invert_yaxis()
        ax.set_xlabel("Value", fontsize=10, color="#5A6578")
        ax.xaxis.set_major_formatter(
            plt.FuncFormatter(lambda x, _p: format_compact_number(x))
        )
        ax.grid(axis="x", alpha=0.25, linestyle="--")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        for bar, val in zip(bars, values):
            ax.text(
                bar.get_width() + max(values) * 0.01,
                bar.get_y() + bar.get_height() / 2,
                format_compact_number(val),
                va="center",
                ha="left",
                fontsize=9,
                color="#1A2332",
            )
        plt.subplots_adjust(left=0.28, right=0.92, top=0.88, bottom=0.08)

    elif chart_type == "pie":
        fig, ax = plt.subplots(figsize=(10, 5.5), facecolor="white")
        total = sum(values) or 1
        min_pct = 5.0

        def _autopct(pct: float) -> str:
            return f"{pct:.0f}%" if pct >= min_pct else ""

        wedges, _texts, autotexts = ax.pie(
            values,
            labels=None,
            autopct=_autopct,
            colors=colors_list,
            startangle=90,
            pctdistance=0.72,
            wedgeprops={"linewidth": 1, "edgecolor": "white"},
        )
        for t in autotexts:
            t.set_fontsize(9)
            t.set_fontweight("bold")
            t.set_color("white")

        legend_labels = [
            f"{lab} — {format_compact_number(val)} ({100 * val / total:.0f}%)"
            for lab, val in zip(labels, values)
        ]
        ax.legend(
            wedges,
            legend_labels,
            loc="center left",
            bbox_to_anchor=(1.02, 0.5),
            fontsize=9,
            frameon=False,
        )
        plt.subplots_adjust(left=0.05, right=0.62, top=0.88, bottom=0.05)

    elif chart_type == "line":
        fig, ax = plt.subplots(figsize=(10, 4.8), facecolor="white")
        ax.plot(
            range(len(labels)),
            values,
            color=CHART_COLORS[0],
            linewidth=2.5,
            marker="o",
            markersize=6,
            markerfacecolor="white",
            markeredgewidth=2,
        )
        ax.set_xticks(range(len(labels)))
        ax.set_xticklabels(labels, rotation=30, ha="right", fontsize=9)
        ax.grid(True, alpha=0.25, linestyle="--")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        plt.subplots_adjust(left=0.08, right=0.96, top=0.88, bottom=0.22)

    else:
        fig, ax = plt.subplots(figsize=(10, 4.8), facecolor="white")
        x_pos = np.arange(len(labels))
        bars = ax.bar(x_pos, values, color=colors_list, width=0.62, edgecolor="white", linewidth=0.5)
        ax.set_xticks(x_pos)
        ax.set_xticklabels(labels, rotation=35, ha="right", fontsize=9)
        ax.yaxis.set_major_formatter(
            plt.FuncFormatter(lambda x, _p: format_compact_number(x))
        )
        ax.grid(axis="y", alpha=0.25, linestyle="--")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        for bar, val in zip(bars, values):
            if val > 0:
                ax.text(
                    bar.get_x() + bar.get_width() / 2,
                    bar.get_height(),
                    format_compact_number(val),
                    ha="center",
                    va="bottom",
                    fontsize=8,
                    color="#1A2332",
                )
        plt.subplots_adjust(left=0.08, right=0.96, top=0.88, bottom=0.28)

    fig.suptitle(title, fontsize=14, fontweight="bold", color="#1A2332", y=0.98)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=160, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    buf.seek(0)
    return buf


# ── PDF page chrome ───────────────────────────────────────────────────────────


def make_pdf_page_callbacks(
    *,
    user_prompt: str,
    generated_at: str,
) -> tuple[Callable, Callable]:
    """Return (on_first_page, on_later_pages) canvas hooks for ReportLab."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import inch

    page_w, page_h = A4
    date_short = generated_at[:10] if generated_at else datetime.utcnow().strftime("%Y-%m-%d")

    def _draw_header_footer(canvas, doc, *, cover: bool = False) -> None:
        canvas.saveState()
        primary = colors.HexColor(BRAND["primary"])
        muted = colors.HexColor(BRAND["text_muted"])

        if not cover:
            canvas.setFillColor(primary)
            canvas.rect(0, page_h - 0.55 * inch, page_w, 0.55 * inch, fill=1, stroke=0)
            canvas.setFillColor(colors.white)
            canvas.setFont(PDF_FONT_BOLD, 9)
            canvas.drawString(0.6 * inch, page_h - 0.38 * inch, BRAND["company"])
            canvas.setFont(PDF_FONT_REGULAR, 8)
            canvas.drawString(
                0.6 * inch + canvas.stringWidth(BRAND["company"], PDF_FONT_BOLD, 9) + 6,
                page_h - 0.38 * inch,
                f"| {BRAND['tagline']}",
            )
            canvas.setFont(PDF_FONT_REGULAR, 8)
            canvas.drawRightString(
                page_w - 0.6 * inch,
                page_h - 0.38 * inch,
                truncate_label(user_prompt, 55),
            )

        canvas.setStrokeColor(colors.HexColor(BRAND["border"]))
        canvas.setLineWidth(0.5)
        canvas.line(0.6 * inch, 0.45 * inch, page_w - 0.6 * inch, 0.45 * inch)

        canvas.setFillColor(muted)
        canvas.setFont(PDF_FONT_REGULAR, 7)
        canvas.drawString(0.6 * inch, 0.28 * inch, BRAND["confidential"])
        canvas.drawCentredString(page_w / 2, 0.28 * inch, f"Generated {date_short} UTC")
        if not cover:
            canvas.drawRightString(page_w - 0.6 * inch, 0.28 * inch, f"Page {doc.page}")
        canvas.restoreState()

    def on_first_page(canvas, doc):
        _draw_header_footer(canvas, doc, cover=True)

    def on_later_pages(canvas, doc):
        _draw_header_footer(canvas, doc, cover=False)

    return on_first_page, on_later_pages


# ── PPTX slide chrome ─────────────────────────────────────────────────────────


def pptx_add_branded_header(slide, prs, subtitle: str = "") -> None:
    """Add brand header band to a content slide."""
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt

    r, g, b = hex_rgb(BRAND["primary"])
    band = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        Inches(0),
        Inches(0),
        prs.slide_width,
        Inches(0.55),
    )
    band.fill.solid()
    band.fill.fore_color.rgb = RGBColor(r, g, b)
    band.line.fill.background()

    left_box = slide.shapes.add_textbox(Inches(0.45), Inches(0.1), Inches(5.5), Inches(0.4))
    tf = left_box.text_frame
    tf.clear()
    p = tf.paragraphs[0]
    p.text = f"{BRAND['company']}  |  {BRAND['tagline']}"
    p.font.size = Pt(11)
    p.font.bold = True
    p.font.color.rgb = RGBColor(255, 255, 255)

    if subtitle:
        right_box = slide.shapes.add_textbox(
            Inches(6.0), Inches(0.1), Inches(6.8), Inches(0.4)
        )
        rtf = right_box.text_frame
        rtf.clear()
        rp = rtf.paragraphs[0]
        rp.text = truncate_label(subtitle, 60)
        rp.font.size = Pt(10)
        rp.font.color.rgb = RGBColor(220, 230, 245)
        rp.alignment = PP_ALIGN.RIGHT


def pptx_add_branded_footer(slide, prs, page_num: int, generated_at: str) -> None:
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt

    date_short = generated_at[:10] if generated_at else ""
    foot = slide.shapes.add_textbox(
        Inches(0.45), Inches(7.05), Inches(12.4), Inches(0.35)
    )
    tf = foot.text_frame
    tf.clear()
    p = tf.paragraphs[0]
    p.text = BRAND["confidential"]
    p.font.size = Pt(8)
    p.font.color.rgb = RGBColor(*hex_rgb(BRAND["text_muted"]))

    mid = slide.shapes.add_textbox(Inches(5.5), Inches(7.05), Inches(2.3), Inches(0.35))
    mtf = mid.text_frame
    mtf.clear()
    mp = mtf.paragraphs[0]
    mp.text = f"Generated {date_short}"
    mp.font.size = Pt(8)
    mp.font.color.rgb = RGBColor(*hex_rgb(BRAND["text_muted"]))
    mp.alignment = PP_ALIGN.CENTER

    pg = slide.shapes.add_textbox(Inches(11.5), Inches(7.05), Inches(1.3), Inches(0.35))
    ptf = pg.text_frame
    ptf.clear()
    pp = ptf.paragraphs[0]
    pp.text = str(page_num)
    pp.font.size = Pt(8)
    pp.font.color.rgb = RGBColor(*hex_rgb(BRAND["text_muted"]))
    pp.alignment = PP_ALIGN.RIGHT


def pptx_add_title_slide(prs, user_prompt: str, meta: dict[str, Any]) -> None:
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches, Pt

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    r, g, b = hex_rgb(BRAND["primary"])
    band = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), prs.slide_width, Inches(2.2))
    band.fill.solid()
    band.fill.fore_color.rgb = RGBColor(r, g, b)
    band.line.fill.background()

    co = slide.shapes.add_textbox(Inches(0.7), Inches(0.45), Inches(11.5), Inches(0.5))
    co.text_frame.text = f"{BRAND['company']}  |  {BRAND['tagline']}"
    co.text_frame.paragraphs[0].font.size = Pt(14)
    co.text_frame.paragraphs[0].font.bold = True
    co.text_frame.paragraphs[0].font.color.rgb = RGBColor(255, 255, 255)

    title = slide.shapes.add_textbox(Inches(0.7), Inches(2.65), Inches(11.8), Inches(1.0))
    ttf = title.text_frame
    ttf.text = BRAND["report_title"]
    ttf.paragraphs[0].font.size = Pt(34)
    ttf.paragraphs[0].font.bold = True
    ttf.paragraphs[0].font.color.rgb = RGBColor(*hex_rgb(BRAND["text"]))

    sub = slide.shapes.add_textbox(Inches(0.7), Inches(3.75), Inches(11.8), Inches(1.2))
    stf = sub.text_frame
    stf.word_wrap = True
    stf.text = user_prompt.strip()
    stf.paragraphs[0].font.size = Pt(20)
    stf.paragraphs[0].font.color.rgb = RGBColor(*hex_rgb(BRAND["primary"]))

    meta_box = slide.shapes.add_textbox(Inches(0.7), Inches(5.0), Inches(11.8), Inches(1.0))
    mtf = meta_box.text_frame
    if meta.get("conversation"):
        count = int(meta.get("turn_count") or 0)
        mtf.text = f"Full conversation · {count} exchange{'s' if count != 1 else ''}"
        p_lead = mtf.add_paragraph()
        p_lead.text = "Prepared for Executive Leadership"
    else:
        mtf.text = "Prepared for Executive Leadership"
    p2 = mtf.add_paragraph()
    p2.text = f"Generated {meta.get('generated_at', '')[:19]} UTC  ·  AI Provider: {meta.get('provider', 'unknown')}"
    for p in mtf.paragraphs:
        p.font.size = Pt(12)
        p.font.color.rgb = RGBColor(*hex_rgb(BRAND["text_muted"]))

    pptx_add_branded_footer(slide, prs, 1, meta.get("generated_at", ""))
