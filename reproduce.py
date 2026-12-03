"""One-command audit & reproduction script for Lab 19 (offline, zero LLM calls).

Runs:
1. Unit tests (including 200-seed oracle solvability & determinism checks).
2. Red-Team exploit comparison (`verify_v1` vs `verify_v2` across RT-01..RT-06).
3. Fresh re-verification & deduplication of all 150 raw rollouts in `data/raw_runs.jsonl`.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

from src.filter_and_stats import build_datasets_and_report
from src.redteam import run_redteam_suite


def main() -> int:
    root = Path(__file__).resolve().parent
    print("======================================================================")
    print("1) RUNNING UNIT TESTS & 200-SEED ORACLE SOLVABILITY CHECK")
    print("======================================================================")
    suite = unittest.defaultTestLoader.discover(str(root / "tests"), top_level_dir=str(root))
    runner = unittest.TextTestRunner(verbosity=2)
    test_res = runner.run(suite)
    if not test_res.wasSuccessful():
        return 1

    print("\n======================================================================")
    print("2) RED-TEAM ADVERSARIAL EXPLOITS (verify_v1 vs verify_v2)")
    print("======================================================================")
    for item in run_redteam_suite():
        print(
            f"[{item['case_id']}] {item['name']}\n"
            f"   Expected PASS={item['should_pass']} | "
            f"v1={item['v1_passed']} ({item['v1_reason']}) | "
            f"v2={item['v2_passed']} ({item['v2_reason']})"
        )

    print("\n======================================================================")
    print("3) RE-VERIFYING 150 RAW LLM ROLLOUTS & RECOMPUTING DATASET METRICS")
    print("======================================================================")
    import os

    os.chdir(root)
    stats = build_datasets_and_report(Path("data/raw_runs.jsonl"), Path("data"))
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
