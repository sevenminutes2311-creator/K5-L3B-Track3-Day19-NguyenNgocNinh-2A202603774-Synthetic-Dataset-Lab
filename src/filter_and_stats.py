"""Re-verify raw rollouts, deduplicate PASS trajectories, build SFT/DPO/Rejected splits,
and compute reproducible statistics for Lab 19 README & grading.

Running `python -m src.filter_and_stats --raw data/raw_runs.jsonl` recomputes EVERY
metric from scratch using `ContractExtractionEnv` and `verify_v2` (zero LLM calls needed).
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from src.env import FIELD_SPECS, ContractExtractionEnv
from src.verifier import extract_json_object, verify_v1, verify_v2


def canonicalize_output(raw_output: str) -> str:
    obj, err = extract_json_object(raw_output)
    if err or obj is None:
        return raw_output.strip()
    lit = obj.get("literal")
    ev = obj.get("evidence_id")
    norm = {
        "literal": lit.strip() if isinstance(lit, str) else lit,
        "evidence_id": ev.strip() if isinstance(ev, str) else ev,
    }
    return json.dumps(norm, ensure_ascii=False, sort_keys=True)


def build_datasets_and_report(raw_path: Path, out_dir: Path) -> dict[str, Any]:
    if not raw_path.exists():
        raise FileNotFoundError(f"Raw runs file not found: {raw_path}")

    env = ContractExtractionEnv()
    raw_records = [
        json.loads(line)
        for line in raw_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    out_dir.mkdir(parents=True, exist_ok=True)

    by_seed: dict[int, list[dict[str, Any]]] = defaultdict(list)
    v1_pass_total = 0
    v2_pass_total = 0
    v1_false_pass_caught_by_v2: list[dict[str, Any]] = []
    failure_counter: Counter[str] = Counter()
    field_totals: Counter[str] = Counter()
    field_passes: Counter[str] = Counter()

    kept_sft: list[dict[str, Any]] = []
    rejected_all: list[dict[str, Any]] = []
    seen_canonical_per_seed: dict[int, set[str]] = defaultdict(set)
    duplicate_pass_dropped = 0

    for rec in raw_records:
        seed = int(rec["seed"])
        raw_out = rec["raw_output"]
        env.reset(seed)
        assert env.task is not None
        tkey = env.task.target_spec["key"]

        v1 = verify_v1(env.task, raw_out)
        v2 = verify_v2(env.task, raw_out)

        v1_pass_total += int(v1.passed)
        v2_pass_total += int(v2.passed)
        field_totals[tkey] += 1
        field_passes[tkey] += int(v2.passed)

        if v1.passed and not v2.passed:
            v1_false_pass_caught_by_v2.append(
                {
                    "run_id": rec["run_id"],
                    "seed": seed,
                    "target_key": tkey,
                    "raw_output": raw_out,
                    "v2_reason": v2.primary_reason,
                    "gold_evidence_id": env.task.gold.gold_evidence_id,
                    "expected_value": env.task.gold.expected_value,
                }
            )

        prompt_text = env.task.build_prompt()
        enriched = {
            "run_id": rec["run_id"],
            "seed": seed,
            "rollout_idx": rec["rollout_idx"],
            "dossier_id": env.task.dossier_id,
            "target_key": tkey,
            "scenario_tags": env.task.scenario_tags,
            "model": rec.get("model"),
            "temperature": rec.get("temperature"),
            "prompt": prompt_text,
            "completion": raw_out,
            "v1_passed": v1.passed,
            "v2_passed": v2.passed,
            "v2_reason": v2.primary_reason,
        }
        by_seed[seed].append(enriched)

        if v2.passed:
            canon = canonicalize_output(raw_out)
            if canon in seen_canonical_per_seed[seed]:
                duplicate_pass_dropped += 1
            else:
                seen_canonical_per_seed[seed].add(canon)
                obj_clean, _ = extract_json_object(raw_out)
                kept_sft.append(
                    {
                        "id": rec["run_id"],
                        "seed": seed,
                        "dossier_id": env.task.dossier_id,
                        "target_key": tkey,
                        "scenario_tags": env.task.scenario_tags,
                        "model": rec.get("model"),
                        "messages": [
                            {
                                "role": "system",
                                "content": 'Bạn là bộ trích xuất dữ liệu hợp đồng chuẩn E15. Chỉ trả về đúng 1 JSON object dạng {"literal": ..., "evidence_id": ...}.',
                            },
                            {"role": "user", "content": prompt_text},
                            {"role": "assistant", "content": json.dumps(obj_clean, ensure_ascii=False)},
                        ],
                        "verifier": "verify_v2",
                        "verdict": v2.primary_reason,
                    }
                )
        else:
            failure_counter[v2.primary_reason] += 1
            rejected_all.append(
                {
                    "id": rec["run_id"],
                    "seed": seed,
                    "dossier_id": env.task.dossier_id,
                    "target_key": tkey,
                    "scenario_tags": env.task.scenario_tags,
                    "model": rec.get("model"),
                    "raw_output": raw_out,
                    "v1_passed": v1.passed,
                    "v2_passed": False,
                    "reason": v2.primary_reason,
                    "parsed_value": v2.parsed_value,
                    "expected_value": v2.expected_value,
                    "declared_evidence_id": v2.declared_evidence_id,
                    "gold_evidence_id": v2.gold_evidence_id,
                }
            )

    dpo_pairs: list[dict[str, Any]] = []
    tasks_at_least_one_pass = 0
    tasks_both_pass_and_fail = 0
    tasks_all_pass = 0
    tasks_all_fail = 0

    for seed in sorted(by_seed.keys()):
        runs = by_seed[seed]
        passes = [r for r in runs if r["v2_passed"]]
        fails = [r for r in runs if not r["v2_passed"]]
        if passes:
            tasks_at_least_one_pass += 1
        if passes and fails:
            tasks_both_pass_and_fail += 1
            best_pass = passes[0]
            # Prefer semantically wrong / wrong-source failures over syntax failures as hard DPO negatives
            fails_ranked = sorted(
                fails,
                key=lambda r: 0 if r["v2_reason"] in ("FAIL_INVALID_JSON", "FAIL_NO_JSON_OBJECT", "FAIL_SCHEMA_KEYS") else 1,
                reverse=True,
            )
            hard_fail = fails_ranked[0]
            obj_chosen, _ = extract_json_object(best_pass["completion"])
            dpo_pairs.append(
                {
                    "pair_id": f"DPO-HS-{seed:04d}",
                    "seed": seed,
                    "dossier_id": best_pass["dossier_id"],
                    "target_key": best_pass["target_key"],
                    "prompt": best_pass["prompt"],
                    "chosen": json.dumps(obj_chosen, ensure_ascii=False),
                    "chosen_run_id": best_pass["run_id"],
                    "rejected": hard_fail["completion"],
                    "rejected_run_id": hard_fail["run_id"],
                    "rejected_reason": hard_fail["v2_reason"],
                }
            )
        elif passes and not fails:
            tasks_all_pass += 1
        else:
            tasks_all_fail += 1

    for path, items in (
        (out_dir / "dataset_kept_sft.jsonl", kept_sft),
        (out_dir / "dataset_dpo_pairs.jsonl", dpo_pairs),
        (out_dir / "dataset_rejected.jsonl", rejected_all),
    ):
        with path.open("w", encoding="utf-8") as f:
            for item in items:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")

    n_runs = len(raw_records)
    n_tasks = len(by_seed)
    k_avg = n_runs / n_tasks if n_tasks else 0.0
    p_hat = v2_pass_total / n_runs if n_runs else 0.0
    theo_mix = 1.0 - (p_hat ** k_avg) - ((1.0 - p_hat) ** k_avg) if n_tasks else 0.0

    stats: dict[str, Any] = {
        "raw_file": str(raw_path),
        "models": sorted({str(r.get("model")) for r in raw_records}),
        "temperatures": sorted({float(r.get("temperature", 0.0)) for r in raw_records}),
        "seed_range": [min(by_seed.keys()), max(by_seed.keys())] if by_seed else None,
        "num_tasks": n_tasks,
        "rollouts_per_task": round(k_avg, 2),
        "total_rollouts": n_runs,
        "v1_pass_rollouts": v1_pass_total,
        "v2_pass_rollouts": v2_pass_total,
        "v1_false_pass_caught_by_v2_count": len(v1_false_pass_caught_by_v2),
        "v1_false_pass_examples": v1_false_pass_caught_by_v2[:5],
        "pass_rate_v2": round(p_hat, 4),
        "duplicate_pass_dropped": duplicate_pass_dropped,
        "kept_sft_unique_samples": len(kept_sft),
        "rejected_rollouts": len(rejected_all),
        "dpo_pairs_count": len(dpo_pairs),
        "tasks_at_least_one_pass": tasks_at_least_one_pass,
        "tasks_both_pass_and_fail": tasks_both_pass_and_fail,
        "tasks_all_pass": tasks_all_pass,
        "tasks_all_fail": tasks_all_fail,
        "empirical_mixed_task_ratio": round(tasks_both_pass_and_fail / n_tasks, 4) if n_tasks else 0.0,
        "theoretical_mixed_task_ratio_uniform_p": round(theo_mix, 4),
        "per_field_accuracy": {
            spec["key"]: {
                "passed": field_passes[spec["key"]],
                "total": field_totals[spec["key"]],
                "rate": round(field_passes[spec["key"]] / field_totals[spec["key"]], 4)
                if field_totals[spec["key"]]
                else 0.0,
            }
            for spec in FIELD_SPECS
        },
        "failure_reasons": dict(failure_counter.most_common()),
    }

    (out_dir / "stats_summary.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Filter rollouts and print reproducible Lab 19 metrics.")
    parser.add_argument("--raw", type=str, default="data/raw_runs.jsonl")
    parser.add_argument("--out-dir", type=str, default="data")
    args = parser.parse_args()

    stats = build_datasets_and_report(Path(args.raw), Path(args.out_dir))
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
