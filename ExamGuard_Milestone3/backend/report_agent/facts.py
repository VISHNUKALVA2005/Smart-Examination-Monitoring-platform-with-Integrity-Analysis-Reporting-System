"""Step 4a: package metrics + score into (a) a facts sheet for the LLM and
(b) deterministic evidence points. Only structured values are ever sent to the
LLM - never candidate-controlled free text (event descriptions), which would be a
prompt-injection channel, and never names/emails (privacy)."""
from __future__ import annotations

from .metrics import EARLY_WINDOW_MINUTES, SessionMetrics
from .scoring import IntegrityScore


def fmt_duration(sec: float) -> str:
    sec = int(round(sec))
    if sec < 60:
        return f"{sec} seconds"
    m, s = divmod(sec, 60)
    if m < 60:
        if s == 0:
            return f"{m} minute{'s' if m != 1 else ''}"
        return f"{m} min {s} s"
    h, m = divmod(m, 60)
    return f"{h} h {m} min"


_IRREGULAR = {"tab switch": "tab switches", "focus loss": "focus losses"}


def plural(n: int, word: str) -> str:
    if n == 1:
        return f"{n} {word}"
    return f"{n} {_IRREGULAR.get(word, word + 's')}"


def build_facts(m: SessionMetrics, s: IntegrityScore, exam_title: str | None = None,
                exam_duration_minutes: int | None = None) -> dict:
    facts: dict = {
        "exam_title": (exam_title or "")[:120] or None,
        "exam_duration_minutes": exam_duration_minutes,
        "active_exam_time": fmt_duration(m.active_duration_sec),
        "integrity_score": int(s.score),
        "score_scale_max": 100,
        "risk_label": f"{s.risk_label} Risk",
        "tab_switches": m.tab_switches,
        f"tab_switches_in_first_{EARLY_WINDOW_MINUTES}_minutes": m.tab_switches_first_20_min,
        "focus_loss_events": m.focus_losses,
        "page_leave_events": m.page_leaves,
        "fullscreen_exits": m.fullscreen_exits,
        "face_absent_intervals": len(m.face_intervals),
        "face_absent_total": fmt_duration(m.face_absent_total_sec) if m.face_intervals else "0 seconds",
        "face_presence_ratio_percent": (None if m.face_presence_ratio is None
                                         else round(m.face_presence_ratio * 100)),
        "longest_focus_loss": fmt_duration(m.max_focus_loss_sec) if m.max_focus_loss_sec else None,
        "longest_page_leave": fmt_duration(m.max_page_leave_sec) if m.max_page_leave_sec else None,
        "rule_alerts": [f"{a.severity.title()}: {a.rule_code}" for a in m.alerts],
        "auto_submitted": bool(m.submission_reason and "automatic" in m.submission_reason.lower()),
    }
    if m.peak_window:
        a, b, n = m.peak_window
        facts["busiest_period"] = f"minutes {a}-{b} of the exam ({n} flagged events)"
    return {k: v for k, v in facts.items() if v is not None}


def build_evidence_points(m: SessionMetrics) -> list[str]:
    pts: list[str] = []
    pts.append(
        f"Browser events: {plural(m.tab_switches, 'tab switch')} "
        f"({m.tab_switches_first_20_min} in the first {EARLY_WINDOW_MINUTES} minutes), "
        f"{plural(m.focus_losses, 'focus loss')}, {plural(m.page_leaves, 'other page leave')}, "
        f"{plural(m.fullscreen_exits, 'fullscreen exit')}.")
    if m.face_presence_ratio is None:
        pts.append("Face presence: no webcam samples were recorded for this session.")
    else:
        pts.append(
            f"Face presence: {round(m.face_presence_ratio * 100)}% of active time; "
            f"{plural(len(m.face_intervals), 'absence interval')} totalling "
            f"{fmt_duration(m.face_absent_total_sec)}.")
    top = sorted(m.face_intervals, key=lambda i: -i.duration_sec)[:3]
    for iv in sorted(top, key=lambda i: i.start_offset_sec):
        mm, ss = divmod(int(iv.start_offset_sec), 60)
        pts.append(f"Face not detected from {mm:02d}:{ss:02d} into the exam for ~{fmt_duration(iv.duration_sec)}.")
    if m.max_focus_loss_sec >= 10:
        pts.append(f"Longest single focus loss: {fmt_duration(m.max_focus_loss_sec)}.")
    if m.max_page_leave_sec >= 10:
        pts.append(f"Longest single absence from the exam page: {fmt_duration(m.max_page_leave_sec)}.")
    if m.peak_window:
        a, b, n = m.peak_window
        pts.append(f"Most activity: minutes {a}-{b} ({n} flagged events).")
    for al in m.alerts:
        pts.append(f"Rule alert [{al.severity.upper()}] {al.rule_code}: {al.explanation}")
    if m.submission_reason:
        pts.append(f"Submission: {m.submission_reason}.")
    pts.append("Webcam checks are sampled about every 20 seconds, so face-absence durations are approximate.")
    return pts


RECOMMENDATIONS = {
    "Low": "No escalation is indicated by the recorded signals; review is at the invigilator's discretion.",
    "Medium": "Review the recorded evidence (event timeline and face-absence intervals) before finalising this assessment.",
    "High": "Prioritise this session for invigilator review of the full evidence timeline; the indicators alone do not establish misconduct.",
}
DISCLAIMER = ("This summary describes recorded monitoring signals for human review. It is not proof of "
              "misconduct; any decision rests with the invigilator.")


def template_summary(m: SessionMetrics, s: IntegrityScore) -> str:
    """Deterministic summary used when no LLM is configured or the LLM output fails validation."""
    parts = []
    bits = []
    if m.tab_switches:
        t = plural(m.tab_switches, "tab switch")
        if m.tab_switches_first_20_min and m.tab_switches_first_20_min != m.tab_switches:
            t += f" ({m.tab_switches_first_20_min} in the first {EARLY_WINDOW_MINUTES} minutes)"
        elif m.tab_switches_first_20_min:
            t += f" in the first {EARLY_WINDOW_MINUTES} minutes"
        bits.append(t)
    if m.focus_losses:
        bits.append(plural(m.focus_losses, "focus-loss event"))
    if m.page_leaves:
        bits.append(plural(m.page_leaves, "additional page-leave event"))
    if m.fullscreen_exits:
        bits.append(plural(m.fullscreen_exits, "fullscreen exit"))
    if bits:
        parts.append("The candidate recorded " + ", ".join(bits[:-1]) + (" and " if len(bits) > 1 else "")
                     + bits[-1] + ".")
    else:
        parts.append("No tab switches, focus losses, page leaves or fullscreen exits were recorded.")
    if m.face_presence_ratio is None:
        parts.append("No webcam face-presence samples were recorded.")
    elif m.face_intervals:
        parts.append(f"Face presence was not detected across {plural(len(m.face_intervals), 'interval')}, "
                     f"totalling {fmt_duration(m.face_absent_total_sec)} "
                     f"(face presence {round(m.face_presence_ratio * 100)}% of active time).")
    else:
        parts.append(f"A face was detected throughout the session (face presence "
                     f"{round(m.face_presence_ratio * 100)}%).")
    parts.append(f"The calculated integrity score is {int(s.score)}/100, indicating {s.risk_label} Risk.")
    parts.append(RECOMMENDATIONS[s.risk_label])
    return " ".join(parts)
