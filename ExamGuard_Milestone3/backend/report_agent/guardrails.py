"""Step 4c: validate LLM output before an invigilator ever sees it.

Checks: numbers grounded in facts, score + risk label stated, no misconduct verdict
language, reasonable length, output language matches the requested one (langdetect).
Any issue -> caller retries once with feedback, then falls back to the template.
"""
from __future__ import annotations

import json
import re

NUM = re.compile(r"\d+(?:\.\d+)?")
VERDICT = re.compile(
    r"\b(cheat(?:ed|ing|er|s)?|guilty|dishonest(?:y)?|fraud(?:ulent)?|plagiari[sz]\w*|"
    r"malpractice|committed misconduct|proves?|proven|confirmed (?:misconduct|cheating))\b", re.I)
MAX_CHARS = 1400


def allowed_numbers(facts: dict) -> set[float]:
    nums = {float(x) for x in NUM.findall(json.dumps(facts))}
    nums.add(100.0)
    return nums


def clean_text(text: str) -> str:
    text = re.sub(r"[*_`#>]+", "", text or "")
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    return re.sub(r"\s+", " ", text).strip()


def validate_summary(text: str, facts: dict, language: str = "en") -> list[str]:
    issues: list[str] = []
    if not text or len(text) < 40:
        return ["output is empty or too short"]
    if len(text) > MAX_CHARS:
        issues.append("output is too long")

    ok = allowed_numbers(facts)
    bad = sorted({n for n in NUM.findall(text) if not any(abs(float(n) - a) < 0.051 for a in ok)})
    if bad:
        issues.append(f"contains numbers not present in the facts: {', '.join(bad)}")

    score = str(facts.get("integrity_score"))
    if not re.search(rf"\b{re.escape(score)}\s*/\s*100\b", text):
        issues.append(f"must state the integrity score as {score}/100")
    if language.lower().startswith("en") and facts.get("risk_label", "").lower() not in text.lower():
        issues.append(f"must state the risk label '{facts.get('risk_label')}'")

    if language.lower().startswith("en"):
        m = VERDICT.search(text)
        if m:
            issues.append(f"contains verdict language ('{m.group(0)}'); describe indicators only")

    try:  # language check; short texts are noisy so only reject confident mismatches
        from langdetect import DetectorFactory, detect_langs
        DetectorFactory.seed = 0
        top = detect_langs(text)[0]
        if top.lang[:2] != language.lower()[:2] and top.prob > 0.9:
            issues.append(f"output appears to be '{top.lang}', expected '{language}'")
    except Exception:
        pass
    return issues
