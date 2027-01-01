"""Server-side Matplotlib & Seaborn chart generation for ExamGuard Analytics.

Uses the non-interactive Agg backend and closes every figure after rendering
to prevent memory leaks. Keeps plotting isolated from database queries.
"""

from __future__ import annotations

import io
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

sns.set_theme(style="whitegrid", context="notebook")

TEAL_PRIMARY = "#1d7775"
INK_DARK = "#173d40"
RISK_COLORS = {
    "Low risk": "#2e8b57",
    "Medium risk": "#d9822b",
    "High risk": "#c0392b",
}
CLUSTER_PALETTE = ["#1d7775", "#d9822b", "#c0392b", "#4c6ef5", "#845ef7"]


def _figure_to_png_bytes(fig: plt.Figure) -> bytes:
    """Serialize a Matplotlib figure to PNG bytes and close the figure."""
    buf = io.BytesIO()
    try:
        fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", facecolor="white")
        buf.seek(0)
        return buf.getvalue()
    finally:
        plt.close(fig)


def _render_empty_figure(title: str, message: str) -> bytes:
    """Render a clean, informative placeholder PNG when no data is available."""
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.axis("off")
    ax.set_title(title, fontsize=13, fontweight="bold", color=INK_DARK, pad=14)
    ax.text(
        0.5,
        0.5,
        message,
        ha="center",
        va="center",
        fontsize=11,
        color="#5b6d68",
        wrap=True,
        bbox={"boxstyle": "round,pad=0.8", "facecolor": "#f7f8f4", "edgecolor": "#d5e1de"},
    )
    return _figure_to_png_bytes(fig)


def render_integrity_distribution_chart(integrity_data: dict[str, Any]) -> bytes:
    """Render Integrity Score Distribution histogram with mean indicator."""
    values = integrity_data.get("histogram_values") or []
    if not values:
        return _render_empty_figure(
            "Integrity Score Distribution (Provisional)",
            "No examination sessions are available to compute integrity scores.",
        )

    fig, ax = plt.subplots(figsize=(8.2, 4.6))
    bins = [0, 20, 40, 60, 80, 100]
    sns.histplot(
        values,
        bins=bins,
        kde=len(set(values)) > 1,
        color=TEAL_PRIMARY,
        edgecolor="white",
        alpha=0.85,
        ax=ax,
    )

    avg_score = integrity_data.get("average_score")
    if avg_score is not None:
        ax.axvline(
            avg_score,
            color="#c0392b",
            linestyle="--",
            linewidth=2,
            label=f"Mean Score: {avg_score:.1f}",
        )
        ax.legend(loc="upper left", frameon=True)

    ax.set_title(
        "Provisional Integrity Score Distribution Across Sessions",
        fontsize=13,
        fontweight="bold",
        color=INK_DARK,
        pad=12,
    )
    ax.set_xlabel("Provisional Integrity Score (0–100)", fontsize=10, color=INK_DARK)
    ax.set_ylabel("Number of Examination Sessions", fontsize=10, color=INK_DARK)
    ax.set_xlim(0, 100)
    ax.set_xticks(bins)
    ax.yaxis.get_major_locator().set_params(integer=True)
    fig.text(
        0.5,
        -0.02,
        "Note: Provisional score weights (Low=-5, Medium=-10, High=-20); review indicator only.",
        ha="center",
        fontsize=8.5,
        color="#64746f",
    )
    return _figure_to_png_bytes(fig)


def render_event_frequency_heatmap(event_frequency_data: dict[str, Any]) -> bytes:
    """Render a frequency-band heatmap: event type vs. number of occurrences per session."""
    matrix = event_frequency_data.get("frequency_heatmap_matrix")
    total_monitored = int(event_frequency_data.get("monitored_events_total") or 0)

    if matrix is None or not isinstance(matrix, pd.DataFrame) or matrix.empty or total_monitored == 0:
        return _render_empty_figure(
            "Malpractice / Event Frequency Heatmap",
            "No monitored events have been recorded for the available examination sessions.",
        )

    fig, ax = plt.subplots(figsize=(8.8, 5.0))
    sns.heatmap(
        matrix,
        cmap="YlGnBu",
        annot=True,
        fmt="d",
        linewidths=0.5,
        linecolor="#eef3f0",
        cbar_kws={"label": "Number of examination sessions"},
        ax=ax,
    )
    ax.set_title(
        "How Often Each Monitoring Event Occurs Across Sessions",
        fontsize=13,
        fontweight="bold",
        color=INK_DARK,
        pad=12,
    )
    ax.set_xlabel("Occurrences of this event within one session", fontsize=10, color=INK_DARK)
    ax.set_ylabel("Recorded event type", fontsize=10, color=INK_DARK)
    ax.set_xticklabels(["0", "1–2", "3–5", "6+"], rotation=0)
    plt.setp(ax.get_yticklabels(), rotation=0, fontsize=9)
    fig.text(
        0.5, 0.01,
        "Cells show how many sessions fall into each event-frequency band.",
        ha="center", fontsize=8, color="#60736d",
    )
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    return _figure_to_png_bytes(fig)


def render_session_clusters_chart(clustering_data: dict[str, Any]) -> bytes:
    """Render K-Means session clustering scatter plot in 2D PCA space."""
    status = clustering_data.get("status")
    assignments = clustering_data.get("assignments") or []
    clusters = clustering_data.get("clusters") or []

    if status != "ok" or not assignments:
        return _render_empty_figure(
            "K-Means Session Clustering",
            clustering_data.get("message")
            or "Insufficient session variation to display K-Means clusters.",
        )

    fig, ax = plt.subplots(figsize=(8.4, 4.8))
    assign_df = pd.DataFrame(assignments)

    for idx, cluster_info in enumerate(clusters):
        cid = cluster_info["cluster_id"]
        label = f"C{cid}: {cluster_info['cluster_label']} (n={cluster_info['session_count']})"
        subset = assign_df[assign_df["cluster_id"] == cid]
        color = CLUSTER_PALETTE[idx % len(CLUSTER_PALETTE)]

        ax.scatter(
            subset["pc1"],
            subset["pc2"],
            s=85,
            alpha=0.85,
            color=color,
            edgecolors="white",
            linewidth=0.9,
            label=label,
        )
        ax.scatter(
            [cluster_info["centroid_pc1"]],
            [cluster_info["centroid_pc2"]],
            marker="X",
            s=170,
            color=color,
            edgecolors=INK_DARK,
            linewidth=1.1,
        )
        for _, pt in subset.iterrows():
            ax.annotate(
                f"S{int(pt['session_id'])}",
                (pt["pc1"], pt["pc2"]),
                textcoords="offset points",
                xytext=(5, 4),
                fontsize=7.5,
                color=INK_DARK,
            )

    explained = clustering_data.get("pca_explained_variance") or []
    pc1_label = (
        f"Principal Component 1 ({explained[0]:.1f}% var)"
        if len(explained) >= 1
        else "Principal Component 1"
    )
    pc2_label = (
        f"Principal Component 2 ({explained[1]:.1f}% var)"
        if len(explained) >= 2
        else "Principal Component 2"
    )

    components = clustering_data.get("pca_components") or []
    def _axis_summary(component):
        features = component.get("top_features") or []
        return ", ".join(item.get("feature", "").replace("_", " ") for item in features[:3]) or "standardized session features"
    ax.set_title(
        "K-Means Session Clustering (Behavioural Similarity)",
        fontsize=13,
        fontweight="bold",
        color=INK_DARK,
        pad=12,
    )
    ax.set_xlabel(pc1_label, fontsize=10, color=INK_DARK)
    ax.set_ylabel(pc2_label, fontsize=10, color=INK_DARK)
    ax.legend(loc="best", fontsize=8.5, frameon=True, title="Behaviour groups")
    fig.text(
        0.5,
        -0.035,
        f"PC1 mainly reflects: {_axis_summary(components[0]) if len(components) > 0 else 'combined features'} | PC2: {_axis_summary(components[1]) if len(components) > 1 else 'not available'}",
        ha="center", fontsize=7.5, color="#526b64",
    )
    fig.text(
        0.5,
        -0.065,
        "Exploratory grouping only; clusters are not proof of misconduct.",
        ha="center",
        fontsize=8.5,
        color="#64746f",
    )
    return _figure_to_png_bytes(fig)


def render_cohort_risk_chart(cohort_data: dict[str, Any]) -> bytes:
    """Render Cohort Risk comparison chart (integrity score + alert severity)."""
    cohorts = cohort_data.get("cohorts") or []
    if not cohorts:
        return _render_empty_figure(
            "Examination Cohort Risk Comparison",
            "No examination cohorts with sessions are available yet.",
        )

    cohort_df = pd.DataFrame(cohorts)
    labels = [
        f"{row['cohort_name'][:22]} (n={row['session_count']})"
        for _, row in cohort_df.iterrows()
    ]
    y_pos = np.arange(len(labels))

    fig_height = max(4.2, 1.8 + 0.75 * len(labels))
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, fig_height), sharey=True)

    bar_colors = [RISK_COLORS.get(r, TEAL_PRIMARY) for r in cohort_df["risk_level"]]
    ax1.barh(y_pos, cohort_df["avg_integrity_score"], color=bar_colors, height=0.55)
    ax1.axvline(85, color="#d9822b", linestyle="--", linewidth=1.2, label="Medium threshold (85)")
    ax1.axvline(60, color="#c0392b", linestyle="--", linewidth=1.2, label="High risk threshold (60)")
    ax1.set_yticks(y_pos)
    ax1.set_yticklabels(labels, fontsize=9.5, color=INK_DARK)
    ax1.set_xlim(0, 105)
    ax1.set_xlabel("Average Provisional Integrity Score", fontsize=9.5, color=INK_DARK)
    ax1.set_title("Avg Integrity Score by Cohort", fontsize=11, fontweight="bold", color=INK_DARK)
    ax1.legend(loc="lower right", fontsize=8)
    for idx, val in enumerate(cohort_df["avg_integrity_score"]):
        ax1.text(min(val + 1.5, 96), idx, f"{val:.1f}", va="center", fontsize=8.5, color=INK_DARK)

    low_vals = cohort_df["avg_low_alerts"].values
    med_vals = cohort_df["avg_medium_alerts"].values
    high_vals = cohort_df["avg_high_alerts"].values

    ax2.barh(y_pos, low_vals, color="#52b788", height=0.55, label="Low severity")
    ax2.barh(y_pos, med_vals, left=low_vals, color="#d9822b", height=0.55, label="Medium severity")
    ax2.barh(
        y_pos,
        high_vals,
        left=low_vals + med_vals,
        color="#c0392b",
        height=0.55,
        label="High severity",
    )
    ax2.set_xlabel("Avg Alerts per Session", fontsize=9.5, color=INK_DARK)
    ax2.set_title("Alert Severity Breakdown per Session", fontsize=11, fontweight="bold", color=INK_DARK)
    ax2.legend(loc="lower right", fontsize=8)

    fig.suptitle(
        "Examination Cohort Risk Profiling (Cohort = examination_id)",
        fontsize=13,
        fontweight="bold",
        color=INK_DARK,
        y=1.02,
    )
    fig.tight_layout()
    return _figure_to_png_bytes(fig)
