"""K-Means Session Clustering for ExamGuard using Scikit-learn.

Groups examination sessions by behavioral and alert feature vectors using
StandardScaler + KMeans with a fixed random_state. Cluster numbers are
arbitrary and are interpreted strictly via actual feature statistics.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler

from analytics.config import AnalyticsConfig, DEFAULT_ANALYTICS_CONFIG
from analytics.data_loader import AnalyticsDataset, build_session_feature_frame


def _describe_cluster(
    avg_alerts: float,
    avg_integrity: float,
    avg_tab_switches: float,
    avg_focus_losses: float,
    avg_face_absences: float,
) -> str:
    """Build a concise, factual summary of observed cluster statistics."""
    drivers = []
    if avg_tab_switches >= 2.0:
        drivers.append(f"avg {avg_tab_switches:.1f} tab switches")
    if avg_focus_losses >= 2.0:
        drivers.append(f"avg {avg_focus_losses:.1f} focus losses")
    if avg_face_absences >= 1.0:
        drivers.append(f"avg {avg_face_absences:.1f} face absences")
    driver_text = f" ({', '.join(drivers)})" if drivers else ""
    return (
        f"Mean {avg_alerts:.2f} alerts and mean provisional integrity score "
        f"{avg_integrity:.1f}{driver_text}."
    )


def run_session_clustering(
    dataset: AnalyticsDataset,
    config: AnalyticsConfig = DEFAULT_ANALYTICS_CONFIG,
    n_clusters: int | None = None,
    session_features: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Scale session behavioral features and run reproducible K-Means clustering."""
    requested_k = int(n_clusters or config.default_n_clusters)
    features_list = list(config.clustering_features)

    features_df = (
        session_features.copy()
        if session_features is not None
        else build_session_feature_frame(dataset, config)
    )

    total_sessions = int(len(features_df))
    if total_sessions < config.min_sessions_for_clustering:
        return {
            "status": "insufficient_data",
            "message": (
                f"At least {config.min_sessions_for_clustering} sessions are required "
                f"for K-Means clustering; found {total_sessions}."
            ),
            "total_sessions": total_sessions,
            "requested_clusters": requested_k,
            "n_clusters": 0,
            "features_used": features_list,
            "pca_explained_variance": [],
            "pca_components": [],
            "axis_explanations": {},
            "clusters": [],
            "assignments": [],
            "disclaimer": (
                "K-Means clusters reflect statistical similarity in monitoring metrics only "
                "and must not be treated as proof of candidate misconduct."
            ),
        }

    feature_matrix = features_df[features_list].copy()

    # Impute missing session durations safely without fabricating arbitrary values when all missing.
    if feature_matrix["session_duration_minutes"].isna().all():
        feature_matrix["session_duration_minutes"] = 0.0
    else:
        median_duration = float(feature_matrix["session_duration_minutes"].median())
        feature_matrix["session_duration_minutes"] = feature_matrix[
            "session_duration_minutes"
        ].fillna(median_duration)

    feature_matrix = feature_matrix.fillna(0.0).astype(float)

    # Verify meaningful variation exists before clustering.
    distinct_vectors = int(len(feature_matrix.drop_duplicates()))
    col_stds = feature_matrix.std(ddof=0)
    varying_cols = [col for col in features_list if col_stds[col] > 1e-9]

    if distinct_vectors < 2 or not varying_cols:
        return {
            "status": "no_variation",
            "message": (
                "Sessions exhibit identical feature values across all clustering dimensions; "
                "cannot form meaningful clusters."
            ),
            "total_sessions": total_sessions,
            "requested_clusters": requested_k,
            "n_clusters": 0,
            "features_used": features_list,
            "pca_explained_variance": [],
            "pca_components": [],
            "axis_explanations": {},
            "clusters": [],
            "assignments": [],
            "disclaimer": (
                "K-Means clusters reflect statistical similarity in monitoring metrics only "
                "and must not be treated as proof of candidate misconduct."
            ),
        }

    effective_k = max(2, min(requested_k, distinct_vectors))

    scaler = StandardScaler()
    scaled_X = scaler.fit_transform(feature_matrix.values)

    kmeans = KMeans(
        n_clusters=effective_k,
        random_state=config.kmeans_random_state,
        n_init=config.kmeans_n_init,
    )
    raw_labels = kmeans.fit_predict(scaled_X)

    # Project onto 2 components for scatter visualization when >= 2 varying columns exist.
    if len(varying_cols) >= 2 and total_sessions >= 2:
        pca = PCA(n_components=2, random_state=config.kmeans_random_state)
        coords = pca.fit_transform(scaled_X)
        explained = [round(float(v) * 100.0, 2) for v in pca.explained_variance_ratio_]
        # PCA axes are weighted combinations of the standardized input features.
        # Expose signed loadings so the dashboard can explain what each axis means.
        loading_rows = []
        for component_index, component in enumerate(pca.components_[:2], start=1):
            ranked = sorted(
                zip(features_list, component.tolist()),
                key=lambda item: abs(item[1]),
                reverse=True,
            )
            loading_rows.append({
                "component": f"PC{component_index}",
                "top_features": [
                    {"feature": name, "loading": round(float(weight), 4)}
                    for name, weight in ranked[:5]
                ],
            })
    else:
        coords = np.column_stack([scaled_X[:, 0], np.zeros(total_sessions)])
        explained = [100.0, 0.0]
        loading_rows = [
            {"component": "PC1", "top_features": [{"feature": varying_cols[0], "loading": 1.0}]},
            {"component": "PC2", "top_features": []},
        ]

    working_df = features_df.copy()
    working_df["raw_cluster"] = raw_labels
    working_df["pc1"] = np.round(coords[:, 0], 4)
    working_df["pc2"] = np.round(coords[:, 1], 4)

    # Order clusters strictly by observed mean total alerts ascending (then score descending)
    # so descriptive labels match actual cluster behavior rather than arbitrary K-Means IDs.
    raw_stats = []
    for cid, grp in working_df.groupby("raw_cluster"):
        raw_stats.append(
            {
                "raw_cluster": int(cid),
                "avg_alerts": float(grp["total_suspicious_alerts"].mean()),
                "avg_integrity": float(grp["integrity_score"].mean()),
            }
        )
    raw_stats.sort(key=lambda item: (item["avg_alerts"], -item["avg_integrity"], item["raw_cluster"]))

    tier_names = (
        ["Low Activity Pattern", "Elevated Activity Pattern"]
        if effective_k == 2
        else [
            "Baseline / Low Activity Pattern",
            "Moderate Activity Pattern",
            "High Alert / Elevated Activity Pattern",
        ]
    )

    label_by_raw: dict[int, str] = {}
    ordered_id_by_raw: dict[int, int] = {}
    for rank, item in enumerate(raw_stats):
        ordered_id_by_raw[item["raw_cluster"]] = rank
        if rank < len(tier_names):
            label_by_raw[item["raw_cluster"]] = tier_names[rank]
        else:
            label_by_raw[item["raw_cluster"]] = f"Activity Group {rank + 1}"

    working_df["cluster_id"] = working_df["raw_cluster"].map(ordered_id_by_raw)
    working_df["cluster_label"] = working_df["raw_cluster"].map(label_by_raw)

    cluster_summaries = []
    for cid in sorted(working_df["cluster_id"].unique()):
        grp = working_df[working_df["cluster_id"] == cid]
        label = str(grp["cluster_label"].iloc[0])
        avg_alerts = float(grp["total_suspicious_alerts"].mean())
        avg_integrity = float(grp["integrity_score"].mean())
        avg_tab = float(grp["tab_switch_count"].mean())
        avg_focus = float(grp["focus_loss_count"].mean())
        avg_face = float(grp["face_absence_count"].mean())

        feature_means = {}
        for col in features_list:
            val = grp[col].mean()
            feature_means[col] = round(float(val), 2) if pd.notna(val) else None

        cluster_summaries.append(
            {
                "cluster_id": int(cid),
                "cluster_label": label,
                "session_count": int(len(grp)),
                "session_ids": [int(s) for s in grp["session_id"].tolist()],
                "avg_integrity_score": round(avg_integrity, 2),
                "feature_means": feature_means,
                "centroid_pc1": round(float(grp["pc1"].mean()), 4),
                "centroid_pc2": round(float(grp["pc2"].mean()), 4),
                "interpretation": _describe_cluster(
                    avg_alerts=avg_alerts,
                    avg_integrity=avg_integrity,
                    avg_tab_switches=avg_tab,
                    avg_focus_losses=avg_focus,
                    avg_face_absences=avg_face,
                ),
            }
        )

    assignments = []
    for _, row in working_df.iterrows():
        dur = row["session_duration_minutes"]
        assignments.append(
            {
                "session_id": int(row["session_id"]),
                "examination_id": (
                    int(row["examination_id"]) if pd.notna(row["examination_id"]) else None
                ),
                "examination_title": str(row["examination_title"]),
                "cluster_id": int(row["cluster_id"]),
                "cluster_label": str(row["cluster_label"]),
                "integrity_score": round(float(row["integrity_score"]), 2),
                "tab_switch_count": int(row["tab_switch_count"]),
                "focus_loss_count": int(row["focus_loss_count"]),
                "face_absence_count": int(row["face_absence_count"]),
                "fullscreen_exit_count": int(row["fullscreen_exit_count"]),
                "page_leave_count": int(row["page_leave_count"]),
                "total_suspicious_alerts": int(row["total_suspicious_alerts"]),
                "session_duration_minutes": round(float(dur), 2) if pd.notna(dur) else None,
                "pc1": float(row["pc1"]),
                "pc2": float(row["pc2"]),
            }
        )

    return {
        "status": "ok",
        "message": f"Clustered {total_sessions} sessions into {effective_k} behavioral clusters.",
        "total_sessions": total_sessions,
        "requested_clusters": requested_k,
        "n_clusters": effective_k,
        "features_used": features_list,
        "pca_explained_variance": explained,
        "pca_components": loading_rows,
        "axis_explanations": {
            "pc1": "Weighted combination of standardized monitoring features; it captures the greatest variance in this dataset.",
            "pc2": "A second, independent weighted combination; it captures the next greatest variance in this dataset.",
        },
        "clusters": cluster_summaries,
        "assignments": assignments,
        "disclaimer": (
            "Cluster IDs are ordered by mean alert count for readability; raw K-Means "
            "labels are arbitrary. Clusters are exploratory groupings for staff review, "
            "not proof of misconduct."
        ),
    }
