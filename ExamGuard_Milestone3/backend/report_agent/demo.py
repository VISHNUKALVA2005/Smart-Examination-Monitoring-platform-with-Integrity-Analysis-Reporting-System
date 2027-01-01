"""Run:  python -m report_agent.demo [--llm]   (from the backend/ folder)

Generates reports for low / medium / high synthetic sessions. Without --llm (or
without AI_REPORT_PROVIDER set) the deterministic template is used.
"""
import argparse

from .agent import IntegrityReportAgent
from .llm import build_llm
from .scenarios import SCENARIOS, build_bundle


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true", help="use the provider from AI_REPORT_PROVIDER")
    args = ap.parse_args()
    agent = IntegrityReportAgent(build_llm() if args.llm else None)
    for i, name in enumerate(SCENARIOS, start=1):
        r = agent.run(build_bundle(name, session_id=i))
        print(f"\n=== {name.upper()} scenario | score {int(r.integrity_score)}/100 "
              f"({r.risk_label} Risk, {r.score_source}) | method={r.generation_method} ===")
        print(r.summary)
        for p in r.evidence_points:
            print("  -", p)
        if r.validation_issues:
            print("  ! validation issues:", r.validation_issues)


if __name__ == "__main__":
    main()
