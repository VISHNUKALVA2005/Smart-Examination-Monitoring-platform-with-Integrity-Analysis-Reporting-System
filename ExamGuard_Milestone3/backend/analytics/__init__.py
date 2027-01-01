"""ExamGuard Data Science Analytics Module.

Provides modular, read-only analytical computations and server-side
visualizations built on top of the existing ExamGuard SQLite database:
- Integrity Score Distribution
- Event Frequency Heatmaps
- K-Means Session Clustering
- Cohort Risk Profiling
"""

from analytics.clustering import run_session_clustering
from analytics.cohort_profiling import compute_cohort_risk_profiles
from analytics.config import AnalyticsConfig, DEFAULT_ANALYTICS_CONFIG
from analytics.data_loader import AnalyticsDataset, build_session_feature_frame, load_analytics_dataset
from analytics.event_frequency import analyze_event_frequency
from analytics.integrity_analysis import analyze_integrity_distribution

__all__ = [
    "AnalyticsConfig",
    "AnalyticsDataset",
    "DEFAULT_ANALYTICS_CONFIG",
    "analyze_event_frequency",
    "analyze_integrity_distribution",
    "build_session_feature_frame",
    "compute_cohort_risk_profiles",
    "load_analytics_dataset",
    "run_session_clustering",
]
