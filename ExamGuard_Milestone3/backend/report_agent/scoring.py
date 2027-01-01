"""Step 3: obtain the integrity score + risk label for a session.

Module 5 (Integrity Scoring) is owned by a teammate. This adapter keeps the agent
decoupled from it:

  1. If `backend/integrity_scoring.py` exists and exposes
         calculate_integrity_score(metrics: SessionMetrics) -> dict | float
     (returning {"score": 0-100, "risk_label": "Low|Medium|High"} or just the score),
     that result is used and tagged source="integrity_scoring_module".
  2. Otherwise the shared Analytics weighted-alert formula (same as the project spec:
     score = 100 - weighted behavioural penalty) is used and tagged
     source="provisional_fallback" so reports are never silently mislabelled.

Risk bands come from the project spec: Low 80-100, Medium 50-79, High 0-49.
"""
from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass, field
from typing import Callable

from .metrics import SessionMetrics

logger = logging.getLogger(__name__)

# Provisional severity weights (points deducted per event) - replace via Module 5.
PROVISIONAL_WEIGHTS = {
    "tab_switch": 3.0,
    "focus_loss": 1.5,
    "page_leave": 2.0,
    "fullscreen_exit": 4.0,
    "face_absence_full_penalty": 80.0,   # points lost if face absent for 100% of the time
    "face_absence_cap": 40.0,
}


@dataclass(frozen=True)
class IntegrityScore:
    score: float
    risk_label: str            # "Low" | "Medium" | "High"
    source: str
    breakdown: dict = field(default_factory=dict)


ScoreProvider = Callable[[SessionMetrics], IntegrityScore]


def risk_label_for(score: float) -> str:
    if score >= 80:
        return "Low"
    if score >= 50:
        return "Medium"
    return "High"


def provisional_score(m: SessionMetrics) -> IntegrityScore:
    """Use the same Pandas analytics score weights for AI reports.

    This keeps the score shown by the AI report consistent with the
    Data Science Analytics integrity-distribution module.
    """
    from analytics.integrity_analysis import calculate_integrity_score

    low = sum(1 for alert in m.alerts if str(alert.severity).lower() == "low")
    medium = sum(1 for alert in m.alerts if str(alert.severity).lower() == "medium")
    high = sum(1 for alert in m.alerts if str(alert.severity).lower() == "high")
    score = float(calculate_integrity_score(low, medium, high))
    breakdown = {
        "low_severity_alerts": low,
        "medium_severity_alerts": medium,
        "high_severity_alerts": high,
        "low_deduction": low * 5.0,
        "medium_deduction": medium * 10.0,
        "high_deduction": high * 20.0,
    }
    return IntegrityScore(score, risk_label_for(score),
                          "analytics_weighted_scoring", breakdown)


def compute_integrity_score(m: SessionMetrics) -> IntegrityScore:
    """Use the teammate's Module 5 if present, else the provisional formula."""
    try:
        mod = importlib.import_module("integrity_scoring")
        fn = getattr(mod, "calculate_integrity_score", None)
        if fn is not None:
            out = fn(m)
            raw = out["score"] if isinstance(out, dict) else out
            score = float(max(0.0, min(100.0, raw)))
            label = (out.get("risk_label") if isinstance(out, dict) else None) or risk_label_for(score)
            label = str(label).replace(" Risk", "").strip().title()
            return IntegrityScore(round(score), label, "integrity_scoring_module",
                                  out.get("breakdown", {}) if isinstance(out, dict) else {})
    except ModuleNotFoundError:
        pass
    except Exception:  # a bug in Module 5 must not break report generation
        logger.exception("integrity_scoring module failed; using provisional score")
    return provisional_score(m)
