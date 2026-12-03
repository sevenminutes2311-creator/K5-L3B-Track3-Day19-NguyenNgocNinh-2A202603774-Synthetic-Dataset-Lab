"""Rollout generator for Lab 19 ContractFields E15 Per-Field Environment.

Supports:
1. `hf` (default, 100% local & free): Hugging Face Transformers (`Qwen/Qwen2.5-0.5B-Instruct`
   or any CausalLM). Prefills each contract prompt once and samples `k` rollouts in parallel.
2. `openai`: Any OpenAI-compatible HTTP endpoint (e.g. Ollama, vLLM, LM Studio, free cloud API).
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request
from pathlib import Path
from typing import Any

from src.env import ContractExtractionEnv
from src.verifier import verify_v1, verify_v2


def _call_openai_compatible(
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
    temperature: float,
    max_new_tokens: int,
) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": 'Bạn là bộ trích xuất dữ liệu hợp đồng chuẩn E15. Chỉ trả về đúng 1 JSON object dạng {"literal": ..., "evidence_id": ...}.',
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": temperature,
        "max_tokens": max_new_tokens,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    return body["choices"][0]["message"]["content"]


class HFGenerator:
    """Batched local HuggingFace generator (prefills prompt once per seed for k rollouts)."""

    def __init__(self, model_id: str, dtype_name: str = "auto", threads: int = 16) -> None:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        torch.set_num_threads(max(1, min(threads, os.cpu_count() or 8)))
        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"

        if dtype_name == "auto":
            torch_dtype = torch.float32 if self.device == "cpu" else torch.float16
        elif dtype_name == "float32":
            torch_dtype = torch.float32
        else:
            torch_dtype = torch.bfloat16

        print(f"[HFGenerator] Loading {model_id} on {self.device} ({torch_dtype})...", flush=True)
        self.tokenizer = AutoTokenizer.from_pretrained(model_id)
        if self.tokenizer.pad_token_id is None:
            self.tokenizer.pad_token = self.tokenizer.eos_token
        self.model = AutoModelForCausalLM.from_pretrained(
            model_id,
            dtype=torch_dtype,
            low_cpu_mem_usage=True,
        ).to(self.device)
        self.model.eval()

    def sample_k(
        self,
        prompt: str,
        k: int,
        temperature: float,
        top_p: float,
        max_new_tokens: int,
        base_rng_seed: int,
    ) -> list[str]:
        torch = self.torch
        messages = [
            {
                "role": "system",
                "content": 'Bạn là bộ trích xuất dữ liệu hợp đồng chuẩn E15. Chỉ trả về đúng 1 JSON object dạng {"literal": ..., "evidence_id": ...}.',
            },
            {"role": "user", "content": prompt},
        ]
        try:
            rendered = self.tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
            )
        except TypeError:
            rendered = self.tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True
            )

        inputs = self.tokenizer(rendered, return_tensors="pt").to(self.device)
        prompt_len = inputs["input_ids"].shape[1]

        torch.manual_seed(base_rng_seed)
        with torch.inference_mode():
            outputs = self.model.generate(
                **inputs,
                do_sample=temperature > 0,
                temperature=temperature if temperature > 0 else 1.0,
                top_p=top_p if temperature > 0 else 1.0,
                num_return_sequences=k,
                max_new_tokens=max_new_tokens,
                pad_token_id=self.tokenizer.pad_token_id,
                eos_token_id=self.tokenizer.eos_token_id,
            )

        return [
            self.tokenizer.decode(seq[prompt_len:], skip_special_tokens=True).strip()
            for seq in outputs
        ]


def run_generation(
    seed_start: int,
    num_tasks: int,
    k_rollouts: int,
    model_id: str,
    backend: str,
    temperature: float,
    top_p: float,
    max_new_tokens: int,
    out_path: Path,
    dtype_name: str = "auto",
    overwrite: bool = False,
    model_label: str | None = None,
) -> dict[str, Any]:
    recorded_model = model_label or model_id
    out_path.parent.mkdir(parents=True, exist_ok=True)

    completed_seeds: set[int] = set()
    if out_path.exists() and not overwrite:
        with out_path.open("r", encoding="utf-8") as f:
            existing_by_seed: dict[int, int] = {}
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    s = int(rec["seed"])
                    existing_by_seed[s] = existing_by_seed.get(s, 0) + 1
            completed_seeds = {s for s, cnt in existing_by_seed.items() if cnt >= k_rollouts}
    elif overwrite and out_path.exists():
        out_path.unlink()

    hf_gen = HFGenerator(model_id, dtype_name=dtype_name) if backend == "hf" else None
    env = ContractExtractionEnv()

    total_pass_v2 = 0
    total_runs = 0
    t_all = time.time()

    with out_path.open("a", encoding="utf-8") as fout:
        for idx in range(num_tasks):
            seed = seed_start + idx
            if seed in completed_seeds:
                print(f"[Skip] seed={seed} already in {out_path.name}", flush=True)
                continue

            t0 = time.time()
            reset_info = env.reset(seed)
            assert env.task is not None
            prompt = reset_info["prompt"]

            if backend == "hf":
                assert hf_gen is not None
                outputs = hf_gen.sample_k(
                    prompt=prompt,
                    k=k_rollouts,
                    temperature=temperature,
                    top_p=top_p,
                    max_new_tokens=max_new_tokens,
                    base_rng_seed=10_000 + seed * 100,
                )
            else:
                base_url = os.environ.get("LLM_BASE_URL", "http://localhost:11434/v1")
                api_key = os.environ.get("LLM_API_KEY", "ollama")
                outputs = [
                    _call_openai_compatible(
                        base_url=base_url,
                        api_key=api_key,
                        model=model_id,
                        prompt=prompt,
                        temperature=temperature,
                        max_new_tokens=max_new_tokens,
                    )
                    for _ in range(k_rollouts)
                ]

            elapsed = time.time() - t0
            seed_v1 = 0
            seed_v2 = 0
            reasons_seen: list[str] = []
            for r_idx, raw_text in enumerate(outputs):
                env.reset(seed)
                env.step({"action": "submit", "payload": raw_text})
                assert env.task is not None
                v1 = verify_v1(env.task, raw_text)
                v2 = verify_v2(env.task, raw_text)

                seed_v1 += int(v1.passed)
                seed_v2 += int(v2.passed)
                total_pass_v2 += int(v2.passed)
                total_runs += 1
                reasons_seen.append(v2.primary_reason)

                record = {
                    "run_id": f"HS-{seed:04d}-r{r_idx:02d}",
                    "seed": seed,
                    "rollout_idx": r_idx,
                    "dossier_id": reset_info["dossier_id"],
                    "target_key": reset_info["target_key"],
                    "scenario_tags": reset_info["scenario_tags"],
                    "model": recorded_model,
                    "backend": backend,
                    "temperature": temperature,
                    "top_p": top_p,
                    "raw_output": raw_text,
                    "v1_passed": v1.passed,
                    "v1_reason": v1.primary_reason,
                    "v2_passed": v2.passed,
                    "v2_reason": v2.primary_reason,
                    "parsed_value": v2.parsed_value,
                    "expected_value": v2.expected_value,
                    "declared_evidence_id": v2.declared_evidence_id,
                    "gold_evidence_id": v2.gold_evidence_id,
                    "latency_sec_batch": round(elapsed, 2),
                }
                fout.write(json.dumps(record, ensure_ascii=False) + "\n")
            fout.flush()
            print(
                f"[{idx + 1:02d}/{num_tasks:02d}] seed={seed:03d} ({reset_info['target_key']}) | "
                f"v1={seed_v1}/{k_rollouts} v2={seed_v2}/{k_rollouts} | {reasons_seen} | {elapsed:.1f}s",
                flush=True,
            )

    summary = {
        "new_runs": total_runs,
        "new_v2_pass": total_pass_v2,
        "elapsed_sec": round(time.time() - t_all, 2),
        "out_path": str(out_path),
    }
    print(f"[Done] {summary}", flush=True)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate and verify ContractFields E15 rollouts.")
    parser.add_argument("--seed-start", type=int, default=0)
    parser.add_argument("--num-tasks", type=int, default=10)
    parser.add_argument("--k", type=int, default=4)
    parser.add_argument("--model", type=str, default="Qwen/Qwen2.5-0.5B-Instruct")
    parser.add_argument("--model-label", type=str, default=None)
    parser.add_argument("--backend", choices=["hf", "openai"], default="hf")
    parser.add_argument("--dtype", choices=["auto", "bfloat16", "float32"], default="auto")
    parser.add_argument("--temperature", type=float, default=0.8)
    parser.add_argument("--top-p", type=float, default=0.95)
    parser.add_argument("--max-new-tokens", type=int, default=68)
    parser.add_argument("--out", type=str, default="data/raw_runs.jsonl")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    run_generation(
        seed_start=args.seed_start,
        num_tasks=args.num_tasks,
        k_rollouts=args.k,
        model_id=args.model,
        backend=args.backend,
        temperature=args.temperature,
        top_p=args.top_p,
        max_new_tokens=args.max_new_tokens,
        out_path=Path(args.out),
        dtype_name=args.dtype,
        overwrite=args.overwrite,
        model_label=args.model_label,
    )


if __name__ == "__main__":
    main()
