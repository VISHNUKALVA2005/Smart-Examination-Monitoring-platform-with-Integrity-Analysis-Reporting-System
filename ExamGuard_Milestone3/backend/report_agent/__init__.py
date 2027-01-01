"""AI Integrity Report Agent (Module 6).

Turns a finished session's structured event log + integrity score into a short,
evidence-grounded natural-language summary for invigilators.

The agent summarises recorded evidence only. It never decides misconduct.
"""
from .agent import GeneratedReport, IntegrityReportAgent
from .metrics import AlertRecord, SessionMetrics, compute_metrics
from .scoring import IntegrityScore, risk_label_for, compute_integrity_score

__all__ = [
    "IntegrityReportAgent", "GeneratedReport", "SessionMetrics", "AlertRecord",
    "compute_metrics", "IntegrityScore", "risk_label_for", "compute_integrity_score",
]
