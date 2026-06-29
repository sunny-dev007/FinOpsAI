"""
ROI calculator — monthly/annual savings and payback estimates.
"""

from __future__ import annotations

from typing import Optional

from config.settings import get_settings

# Rough implementation effort cost (INR) by complexity — for payback estimate
_EFFORT_COST_INR = {"Low": 5_000, "Medium": 25_000, "High": 100_000}


def inr_to_usd(inr: float) -> float:
    rate = float(getattr(get_settings(), "recommendations_inr_to_usd", 1 / 83.5))
    return round(inr * rate, 2)


def usd_to_inr(usd: float) -> float:
    rate = float(getattr(get_settings(), "recommendations_inr_to_usd", 1 / 83.5))
    if rate <= 0:
        return round(usd, 2)
    return round(usd / rate, 2)


def compute_savings(
    monthly_inr: Optional[float],
    monthly_usd: Optional[float],
) -> tuple[Optional[float], Optional[float], Optional[float], Optional[float]]:
    """
    Return (monthly_inr, monthly_usd, annual_inr, annual_usd).
    Fills missing currency using configured FX rate.
    """
    mi = monthly_inr
    mu = monthly_usd
    if mi is not None and mu is None:
        mu = inr_to_usd(mi)
    elif mu is not None and mi is None:
        mi = usd_to_inr(mu)
    if mi is None:
        return None, None, None, None
    ai = round(mi * 12, 2)
    au = round((mu or inr_to_usd(mi)) * 12, 2)
    return round(mi, 2), mu, ai, au


def estimate_payback_months(
    annual_savings_inr: Optional[float],
    complexity: str,
) -> Optional[float]:
    """Months to recover estimated implementation effort from savings."""
    if not annual_savings_inr or annual_savings_inr <= 0:
        return None
    effort = _EFFORT_COST_INR.get(complexity, _EFFORT_COST_INR["Medium"])
    monthly = annual_savings_inr / 12
    if monthly <= 0:
        return None
    return round(effort / monthly, 1)
