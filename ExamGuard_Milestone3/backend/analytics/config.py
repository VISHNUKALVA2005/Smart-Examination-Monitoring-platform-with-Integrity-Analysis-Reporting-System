"""Configuration defaults for the ExamGuard Data Science Analytics Module.

IMPORTANT NOTICE:
The integrity score weights and cohort risk thresholds defined here are
provisional defaults created for administrative analytics and testing.
They are NOT an official academic-integrity standard, and calculated
integrity scores or risk tiers must be used only as review indicators —
never as standalone proof of candidate misconduct.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class IntegrityScoreWeights:
    """Provisional severity-based point deductions from a 100-point baseline.

    Formula:
        integrity_score = max(0.0, min(100.0, 100.0 - (
            low_alerts * low_deduction
            + medium_alerts * medium_deduction
            + high_alerts * high_deduction
        )))
    """

    base_score: float = 100.0
    min_score: float = 0.0
    max_score: float = 100.0
    low_deduction: float = 5.0
    medium_deduction: float = 10.0
    high_deduction: float = 20.0


@dataclass(frozen=True)
class CohortRiskThresholds:
    """Configurable thresholds for classifying examination cohort risk tiers.

    Because the existing database schema has no explicit cohort column,
    cohorts are initially defined by ``examination_id`` (all candidates
    participating in the same examination).
    """

    high_risk_max_avg_integrity: float = 60.0
    high_risk_min_avg_high_alerts: float = 1.5
    high_risk_min_avg_total_alerts: float = 4.0

    medium_risk_max_avg_integrity: float = 85.0
    medium_risk_min_avg_medium_alerts: float = 1.5
    medium_risk_min_avg_total_alerts: float = 1.5


@dataclass(frozen=True)
class AnalyticsConfig:
    """Centralized, immutable configuration for all analytics submodules."""

    integrity_weights: IntegrityScoreWeights = IntegrityScoreWeights()
    cohort_thresholds: CohortRiskThresholds = CohortRiskThresholds()

    score_bins: tuple[tuple[str, float, float], ...] = (
        ("0-20", 0.0, 20.0),
        ("21-40", 20.0, 40.0),
        ("41-60", 40.0, 60.0),
        ("61-80", 60.0, 80.0),
        ("81-100", 80.0, 100.0),
    )

    analyzed_event_types: tuple[str, ...] = (
        "TAB_SWITCH",
        "FOCUS_LOST",
        "FOCUS_GAINED",
        "PAGE_LEAVE",
        "PAGE_RETURN",
        "FACE_ABSENT",
        "FACE_DETECTED",
        "FULLSCREEN_EXIT",
        "USER_INTERACTION",
    )

    clustering_features: tuple[str, ...] = (
        "tab_switch_count",
        "focus_loss_count",
        "face_absence_count",
        "face_presence_ratio",
        "fullscreen_exit_count",
        "page_leave_count",
        "total_suspicious_alerts",
        "low_severity_alerts",
        "medium_severity_alerts",
        "high_severity_alerts",
        "session_duration_minutes",
    )

    default_n_clusters: int = 3
    min_sessions_for_clustering: int = 3
    kmeans_random_state: int = 42
    kmeans_n_init: int = 10

    # Explicit read-only platform-wide analytics access list for designated
    # invigilators (currently James Bond, user_id=5). Expands analytics scope
    # only; never grants exam-management or administrative permissions.
    platform_wide_invigilator_ids: frozenset[int] = frozenset({5})
    platform_wide_invigilator_emails: frozenset[str] = frozenset(
        {"jamesbond007@gmail.com"}
    )


DEFAULT_ANALYTICS_CONFIG = AnalyticsConfig()
