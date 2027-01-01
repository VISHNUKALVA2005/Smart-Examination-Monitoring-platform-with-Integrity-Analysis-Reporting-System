"""Event Frequency & Heatmap analysis for ExamGuard.

Aggregates actual SessionEvent records by event type, session, and hour
of day (UTC) and prepares Pandas matrices for Seaborn heatmap rendering.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from analytics.config import AnalyticsConfig, DEFAULT_ANALYTICS_CONFIG
from analytics.data_loader import AnalyticsDataset


def analyze_event_frequency(
    dataset: AnalyticsDataset,
    config: AnalyticsConfig = DEFAULT_ANALYTICS_CONFIG,
) -> dict[str, Any]:
    """Compute event-type counts, per-session breakdown, and hourly heatmap matrix."""
    events_df = dataset.session_events
    all_hours = list(range(24))
    canonical_types = list(config.analyzed_event_types)

    if events_df.empty:
        empty_matrix = pd.DataFrame(0, index=canonical_types, columns=all_hours, dtype=int)
        return {
            "total_events": 0,
            "monitored_events_total": 0,
            "unique_sessions_with_events": 0,
            "event_type_counts": {ev_type: 0 for ev_type in canonical_types},
            "all_event_type_counts": {},
            "hourly_totals": {str(h): 0 for h in all_hours},
            "heatmap_hours": all_hours,
            "heatmap_event_types": canonical_types,
            "heatmap_matrix": empty_matrix,
            "heatmap_records": [
                {"event_type": ev, "counts_by_hour": {str(h): 0 for h in all_hours}}
                for ev in canonical_types
            ],
            "session_event_breakdown": [],
            "frequency_bands": ["0", "1-2", "3-5", "6+"],
            "frequency_heatmap_records": [
                {"event_type": ev, "session_counts": {"0": 0, "1-2": 0, "3-5": 0, "6+": 0}}
                for ev in canonical_types
            ],
            "frequency_heatmap_matrix": pd.DataFrame(0, index=canonical_types, columns=["0", "1-2", "3-5", "6+"], dtype=int),
        }

    total_events = int(len(events_df))
    unique_sessions = int(events_df["session_id"].nunique())

    raw_counts = events_df["event_type"].value_counts().to_dict()
    all_event_type_counts = {str(k): int(v) for k, v in sorted(raw_counts.items())}

    monitored_counts = {
        ev_type: int(raw_counts.get(ev_type, 0))
        for ev_type in canonical_types
    }
    monitored_events_total = sum(monitored_counts.values())

    # Include any extra event types observed in monitored subset or keep canonical rows.
    valid_hour_df = events_df.dropna(subset=["hour_of_day"]).copy()
    if not valid_hour_df.empty:
        valid_hour_df["hour_of_day"] = valid_hour_df["hour_of_day"].astype(int)
        monitored_df = valid_hour_df[valid_hour_df["event_type"].isin(canonical_types)]
        if not monitored_df.empty:
            pivot = (
                monitored_df.groupby(["event_type", "hour_of_day"])
                .size()
                .unstack(fill_value=0)
            )
            heatmap_matrix = pivot.reindex(
                index=canonical_types,
                columns=all_hours,
                fill_value=0,
            ).astype(int)
        else:
            heatmap_matrix = pd.DataFrame(0, index=canonical_types, columns=all_hours, dtype=int)
    else:
        heatmap_matrix = pd.DataFrame(0, index=canonical_types, columns=all_hours, dtype=int)

    hourly_sums = heatmap_matrix.sum(axis=0).to_dict()
    hourly_totals = {str(h): int(hourly_sums.get(h, 0)) for h in all_hours}

    heatmap_records = [
        {
            "event_type": ev_type,
            "total": int(heatmap_matrix.loc[ev_type].sum()),
            "counts_by_hour": {
                str(h): int(heatmap_matrix.loc[ev_type, h])
                for h in all_hours
            },
        }
        for ev_type in canonical_types
    ]

    # Per-session event counts for monitored event types.
    monitored_all = events_df[events_df["event_type"].isin(canonical_types)]
    session_breakdown = []
    if not monitored_all.empty:
        sess_pivot = (
            monitored_all.groupby(["session_id", "event_type"])
            .size()
            .unstack(fill_value=0)
        )
        total_by_session = events_df.groupby("session_id").size().to_dict()
        for sid, row in sess_pivot.iterrows():
            counts = {ev: int(row[ev]) if ev in row.index else 0 for ev in canonical_types}
            session_breakdown.append(
                {
                    "session_id": int(sid),
                    "total_events": int(total_by_session.get(sid, sum(counts.values()))),
                    "monitored_events": sum(counts.values()),
                    "event_counts": counts,
                }
            )
    else:
        for sid, grp in events_df.groupby("session_id"):
            session_breakdown.append(
                {
                    "session_id": int(sid),
                    "total_events": int(len(grp)),
                    "monitored_events": 0,
                    "event_counts": {ev: 0 for ev in canonical_types},
                }
            )

    # Distribution heatmap: for each event type, count how many sessions
    # recorded 0, 1-2, 3-5, or 6+ occurrences. This answers "how often do
    # candidates exhibit each behaviour?" rather than plotting clock time.
    session_ids = sorted(int(v) for v in dataset.sessions["session_id"].tolist())
    frequency_bands = ["0", "1-2", "3-5", "6+"]
    frequency_matrix = pd.DataFrame(0, index=canonical_types, columns=frequency_bands, dtype=int)
    count_lookup = {}
    if not monitored_all.empty:
        count_lookup = (
            monitored_all.groupby(["session_id", "event_type"]).size().to_dict()
        )
    for event_type in canonical_types:
        for session_id in session_ids:
            count = int(count_lookup.get((session_id, event_type), 0))
            band = "0" if count == 0 else "1-2" if count <= 2 else "3-5" if count <= 5 else "6+"
            frequency_matrix.loc[event_type, band] += 1
    frequency_records = [
        {"event_type": event_type,
         "session_counts": {band: int(frequency_matrix.loc[event_type, band]) for band in frequency_bands},
         "total_occurrences": int(monitored_counts.get(event_type, 0))}
        for event_type in canonical_types
    ]

    return {
        "total_events": total_events,
        "monitored_events_total": monitored_events_total,
        "unique_sessions_with_events": unique_sessions,
        "event_type_counts": monitored_counts,
        "all_event_type_counts": all_event_type_counts,
        "hourly_totals": hourly_totals,
        "heatmap_hours": all_hours,
        "heatmap_event_types": canonical_types,
        "heatmap_matrix": heatmap_matrix,
        "heatmap_records": heatmap_records,
        "session_event_breakdown": session_breakdown,
        "frequency_bands": frequency_bands,
        "frequency_heatmap_records": frequency_records,
        "frequency_heatmap_matrix": frequency_matrix,
    }
