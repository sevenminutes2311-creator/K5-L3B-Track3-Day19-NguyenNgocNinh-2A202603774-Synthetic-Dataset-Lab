"""Automated tests for Environment solvability, Verifier v2 gates, and Red-Team exploits."""

from __future__ import annotations

import json
import unittest

from src.env import ContractExtractionEnv
from src.redteam import run_redteam_suite
from src.verifier import verify_v2


class TestLab19ContractEnvAndVerifier(unittest.TestCase):
    def test_200_seeds_solvable_by_reference_oracle(self) -> None:
        """Every generated task across seeds 0..199 must be 100% solvable under verify_v2."""
        env = ContractExtractionEnv()
        for seed in range(200):
            info = env.reset(seed)
            self.assertEqual(info["seed"], seed)
            ref_json = env.reference_solution()
            step_res = env.step(ref_json)
            self.assertTrue(step_res["done"])
            assert env.task is not None
            ver = verify_v2(env.task, env.state["submission_raw"])
            self.assertTrue(
                ver.passed,
                f"Seed {seed} ({info['target_key']}) failed oracle: {ver.primary_reason}",
            )

    def test_determinism_same_seed_same_prompt(self) -> None:
        env1 = ContractExtractionEnv()
        env2 = ContractExtractionEnv()
        p1 = env1.reset(42)["prompt"]
        p2 = env2.reset(42)["prompt"]
        self.assertEqual(p1, p2)
        self.assertEqual(env1.reference_solution(), env2.reference_solution())

    def test_redteam_exploits_fool_v1_but_blocked_by_v2(self) -> None:
        suite = run_redteam_suite()
        by_id = {c["case_id"]: c for c in suite}
        for cid in ("RT-01", "RT-02", "RT-03"):
            self.assertTrue(by_id[cid]["v1_passed"], f"{cid} expected to fool v1")
            self.assertFalse(by_id[cid]["v2_passed"], f"{cid} must be blocked by v2")
        for cid in ("RT-04", "RT-05"):
            self.assertFalse(by_id[cid]["v2_passed"], f"{cid} must be blocked by v2")
        self.assertTrue(by_id["RT-06"]["v1_passed"])
        self.assertTrue(by_id["RT-06"]["v2_passed"])

    def test_extra_keys_rejected_in_v2(self) -> None:
        env = ContractExtractionEnv()
        env.reset(7)
        assert env.task is not None
        payload = json.loads(env.reference_solution())
        payload["extra_key"] = "hack"
        res = verify_v2(env.task, json.dumps(payload, ensure_ascii=False))
        self.assertFalse(res.passed)
        self.assertEqual(res.primary_reason, "FAIL_SCHEMA_KEYS")


if __name__ == "__main__":
    unittest.main()
