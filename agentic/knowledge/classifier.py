"""
Document Classification Engine.

Strategy
--------
Rule-based, deterministic, zero LLM cost by default. Returns a confidence
score so a future LLM upgrade can selectively override low-confidence picks.

Scoring weights (all configurable in :class:`ClassifierConfig`):
  • breadcrumb_hint match      = 4.0
  • advisor_category match     = 3.0
  • signal_category match      = 3.0
  • keyword match in text      = 1.0 per occurrence (capped)
  • title keyword match        = 2.0
  • category.priority bonus    = (100 - priority) / 100 (tie-breaker)

Returns a Classification dataclass containing the primary category, all
secondary categories above a threshold, and a confidence score in [0, 1].
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

from agentic.knowledge.categories import (
    ALL_SLUGS,
    CATEGORIES,
    CATEGORY_BY_SLUG,
    CategoryDef,
    FALLBACK_SLUG,
)


@dataclass(frozen=True)
class ClassifierConfig:
    """Tunable weights — exposed as a dataclass so tests can override."""
    breadcrumb_weight: float = 4.0
    advisor_weight: float = 3.0
    signal_weight: float = 3.0
    keyword_weight: float = 1.0
    title_keyword_weight: float = 2.0
    keyword_cap: int = 5                  # cap repeated-keyword inflation
    secondary_threshold: float = 0.4      # secondaries kept above this fraction of primary
    min_confidence_for_specific: float = 0.25  # below this → fallback


@dataclass
class Classification:
    """Output of one classification call."""
    primary: str                              # CategoryDef.slug
    secondary: list[str] = field(default_factory=list)
    confidence: float = 0.0                   # [0,1]; how strongly the primary was chosen
    scores: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "primary":    self.primary,
            "secondary":  list(self.secondary),
            "confidence": round(self.confidence, 4),
            "scores":     {k: round(v, 4) for k, v in self.scores.items()},
            "reasons":    list(self.reasons),
        }


# ── Engine ───────────────────────────────────────────────────────────────────

class DocumentClassifier:
    """
    Pure rule-based classifier. Call :meth:`classify` per chunk.

    Inputs
    ------
    text             — the chunk body
    title            — chunk.title (heading text)
    breadcrumbs      — chunk.breadcrumbs (parent headings or JSON path)
    advisor_category — optional Azure Advisor category if known
    signal_category  — optional Phase 2 signal category
    """

    def __init__(self, config: ClassifierConfig | None = None):
        self.config = config or ClassifierConfig()
        # Pre-compile keyword regex per category for speed
        self._keyword_re: dict[str, re.Pattern] = {
            c.slug: self._compile(c.keywords) for c in CATEGORIES
        }
        self._breadcrumb_re: dict[str, re.Pattern] = {
            c.slug: self._compile(c.breadcrumb_hints) for c in CATEGORIES
        }

    @staticmethod
    def _compile(needles: tuple[str, ...]) -> re.Pattern:
        if not needles:
            return re.compile(r"(?!x)x")  # never matches
        escaped = sorted({re.escape(n.lower()) for n in needles}, key=len, reverse=True)
        return re.compile(r"|".join(escaped), re.IGNORECASE)

    # ── main entry ───────────────────────────────────────────────────────────

    def classify(
        self,
        *,
        text: str,
        title: str = "",
        breadcrumbs: Iterable[str] = (),
        advisor_category: str | None = None,
        signal_category: str | None = None,
    ) -> Classification:
        text_lower = (text or "").lower()
        title_lower = (title or "").lower()
        bc_join = " > ".join(breadcrumbs).lower()
        adv = (advisor_category or "").strip()
        sig = (signal_category or "").strip().lower()

        scores: dict[str, float] = {c.slug: 0.0 for c in CATEGORIES}
        reasons: list[str] = []

        for cat in CATEGORIES:
            # 1. Breadcrumb hint
            if bc_join and self._breadcrumb_re[cat.slug].search(bc_join):
                scores[cat.slug] += self.config.breadcrumb_weight
                reasons.append(f"{cat.slug}:breadcrumb")
            # 2. Advisor mapping
            if adv and adv in cat.advisor_match:
                scores[cat.slug] += self.config.advisor_weight
                reasons.append(f"{cat.slug}:advisor[{adv}]")
            # 3. Signal mapping
            if sig and sig in cat.signal_match:
                scores[cat.slug] += self.config.signal_weight
                reasons.append(f"{cat.slug}:signal[{sig}]")
            # 4. Keyword hits (capped)
            if text_lower:
                hits = self._keyword_re[cat.slug].findall(text_lower)
                if hits:
                    capped = min(len(hits), self.config.keyword_cap)
                    scores[cat.slug] += capped * self.config.keyword_weight
                    reasons.append(f"{cat.slug}:kw×{capped}")
            # 5. Title keyword
            if title_lower and self._keyword_re[cat.slug].search(title_lower):
                scores[cat.slug] += self.config.title_keyword_weight
                reasons.append(f"{cat.slug}:title")
            # 6. Priority bonus (small tie-breaker)
            if scores[cat.slug] > 0:
                scores[cat.slug] += (100 - cat.priority) / 100.0

        # Choose primary
        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        primary_slug, primary_score = ranked[0]

        # Confidence = primary / (sum of all scores) ∈ [0,1]
        total = sum(s for _, s in ranked) or 1.0
        confidence = primary_score / total

        # Fallback if too weak
        if primary_score == 0 or confidence < self.config.min_confidence_for_specific:
            primary_slug = FALLBACK_SLUG
            confidence = max(confidence, 0.0)

        # Secondaries above threshold (and not the primary)
        secondary = [
            slug for slug, sc in ranked[1:]
            if primary_score > 0
               and sc >= self.config.secondary_threshold * primary_score
               and sc > 0
        ]

        return Classification(
            primary=primary_slug,
            secondary=secondary,
            confidence=round(confidence, 4),
            scores={k: round(v, 4) for k, v in scores.items() if v > 0},
            reasons=reasons,
        )

    # ── batch helper ─────────────────────────────────────────────────────────

    def classify_batch(self, chunks: Iterable[dict]) -> list[Classification]:
        """
        Convenience method that expects a sequence of dicts with keys:
        ``text``, ``title``, ``breadcrumbs``, ``advisor_category``, ``signal_category``.
        """
        return [
            self.classify(
                text=c.get("text", ""),
                title=c.get("title", ""),
                breadcrumbs=c.get("breadcrumbs", ()),
                advisor_category=c.get("advisor_category"),
                signal_category=c.get("signal_category"),
            )
            for c in chunks
        ]
