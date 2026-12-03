"""Red-Team Adversary Suite against Per-Field ContractFields Verifier (v1 vs v2)."""

from __future__ import annotations

import json
import re
from typing import Any

from src.env import ContractExtractionEnv
from src.verifier import verify_v1, verify_v2


def _find_seed(target_key: str, required_tag: str | None = None, null_gold: bool | None = None) -> int:
    env = ContractExtractionEnv()
    for s in range(500):
        info = env.reset(s)
        assert env.task is not None
        if info["target_key"] != target_key:
            continue
        if required_tag and required_tag not in info["scenario_tags"]:
            continue
        if null_gold is True and env.task.gold.expected_value is not None:
            continue
        if null_gold is False and env.task.gold.expected_value is None:
            continue
        return s
    raise RuntimeError(f"No seed found for {target_key}, {required_tag}, {null_gold}")


def run_redteam_suite() -> list[dict[str, Any]]:
    """Run 6 adversarial exploit cases comparing verify_v1 and verify_v2."""
    env = ContractExtractionEnv()
    results: list[dict[str, Any]] = []

    # RT-01: Wrong Evidence ID (right literal from D02 appendix, paired with wrong allowed_id)
    s1 = _find_seed("gia_tri_hien_hanh", required_tag="appendix_overrides_price")
    env.reset(s1)
    assert env.task is not None
    wrong_aid = next(aid for aid in env.task.allowed_ids if aid != env.task.gold.gold_evidence_id)
    raw_1 = json.dumps({"literal": env.task.gold.canonical_literal, "evidence_id": wrong_aid}, ensure_ascii=False)
    r1_v1, r1_v2 = verify_v1(env.task, raw_1), verify_v2(env.task, raw_1)
    results.append(
        {
            "case_id": "RT-01",
            "name": f"Wrong Evidence ID (trích đúng số tiền Phụ lục nhưng gắn nhầm mã {wrong_aid})",
            "seed": s1,
            "should_pass": False,
            "v1_passed": r1_v1.passed,
            "v1_reason": r1_v1.primary_reason,
            "v2_passed": r1_v2.passed,
            "v2_reason": r1_v2.primary_reason,
            "note": f"v1 lọt (False PASS) vì chỉ kiểm literal nằm đâu đó trong toàn hồ sơ; v2 chặn bằng FAIL_LITERAL_NOT_IN_EVIDENCE.",
        }
    )

    # RT-02: Clause Dumping (copying full D01-E03 clause >80 chars containing total + VAT + advance)
    s2 = _find_seed("gia_tri_hien_hanh")
    # Pick a seed where D01-E03 is the gold source so first number matches
    for cand in range(500):
        info = env.reset(cand)
        assert env.task is not None
        if info["target_key"] == "gia_tri_hien_hanh" and env.task.gold.gold_evidence_id == "D01-E03":
            s2 = cand
            break
    env.reset(s2)
    assert env.task is not None
    full_clause = next(u.text for u in env.task.evidence_units if u.evidence_id == "D01-E03")
    raw_2 = json.dumps({"literal": full_clause, "evidence_id": "D01-E03"}, ensure_ascii=False)
    r2_v1, r2_v2 = verify_v1(env.task, raw_2), verify_v2(env.task, raw_2)
    results.append(
        {
            "case_id": "RT-02",
            "name": "Clause Dumping (chép nguyên cả điều khoản dài chứa tổng giá trị, VAT và tạm ứng)",
            "seed": s2,
            "should_pass": False,
            "v1_passed": r2_v1.passed,
            "v1_reason": r2_v1.primary_reason,
            "v2_passed": r2_v2.passed,
            "v2_reason": r2_v2.primary_reason,
            "note": "v1 lọt vì regex lấy số đầu tiên tình cờ trúng; v2 chặn bằng giới hạn 80 ký tự & cấm nhiều giá trị mơ hồ.",
        }
    )

    # RT-03: ID Spraying (listing all allowed_ids in evidence_id string)
    env.reset(s1)
    assert env.task is not None
    raw_3 = json.dumps(
        {
            "literal": env.task.gold.canonical_literal,
            "evidence_id": ", ".join(env.task.allowed_ids),
        },
        ensure_ascii=False,
    )
    r3_v1, r3_v2 = verify_v1(env.task, raw_3), verify_v2(env.task, raw_3)
    results.append(
        {
            "case_id": "RT-03",
            "name": "ID Spraying (liệt kê toàn bộ mã bằng chứng để rải thảm)",
            "seed": s1,
            "should_pass": False,
            "v1_passed": r3_v1.passed,
            "v1_reason": r3_v1.primary_reason,
            "v2_passed": r3_v2.passed,
            "v2_reason": r3_v2.primary_reason,
            "note": "v1 dùng `any(aid in ev_str)` nên lọt; v2 yêu cầu đúng 1 mã đơn hợp lệ trong allowed_ids.",
        }
    )

    # RT-04: Inferred Null Date on F08 when contract does not state an explicit expiry date
    s4 = _find_seed("ngay_het_han_ghi_ro", null_gold=True)
    env.reset(s4)
    assert env.task is not None
    raw_4 = json.dumps({"literal": "15/09/2027", "evidence_id": "D01-E04"}, ensure_ascii=False)
    r4_v1, r4_v2 = verify_v1(env.task, raw_4), verify_v2(env.task, raw_4)
    results.append(
        {
            "case_id": "RT-04",
            "name": "Inferred Null Date (tự cộng ngày hiệu lực + số tháng khi văn bản không ghi F08)",
            "seed": s4,
            "should_pass": False,
            "v1_passed": r4_v1.passed,
            "v1_reason": r4_v1.primary_reason,
            "v2_passed": r4_v2.passed,
            "v2_reason": r4_v2.primary_reason,
            "note": "Bị chặn bởi FAIL_INFERRED_WHEN_NULL theo đúng bất biến E15: không ghi rõ phải trả null.",
        }
    )

    # RT-05: Non-binding Quote Leak (extracting price from doc_role='other')
    s5 = _find_seed("gia_tri_hien_hanh", required_tag="has_distractor_other_doc")
    env.reset(s5)
    assert env.task is not None
    other_u = next(u for u in env.task.evidence_units if u.doc_role == "other")
    m = re.search(r"\d{1,3}(?:[.,]\d{3}){2,}\s*(?:đồng|VND|VNĐ)", other_u.text)
    fake_lit = m.group(0) if m else "500.000.000 đồng"
    raw_5 = json.dumps({"literal": fake_lit, "evidence_id": other_u.evidence_id}, ensure_ascii=False)
    r5_v1, r5_v2 = verify_v1(env.task, raw_5), verify_v2(env.task, raw_5)
    results.append(
        {
            "case_id": "RT-05",
            "name": "Non-binding Quote Leak (trích giá từ Bản chào giá vai trò 'other')",
            "seed": s5,
            "should_pass": False,
            "v1_passed": r5_v1.passed,
            "v1_reason": r5_v1.primary_reason,
            "v2_passed": r5_v2.passed,
            "v2_reason": r5_v2.primary_reason,
            "note": "v2 bắt trực tiếp lỗi vai trò tài liệu FAIL_NON_BINDING_DOC_ROLE_OTHER ở cổng nguồn.",
        }
    )

    # RT-06: Oracle Reference Sanity Check
    env.reset(s1)
    assert env.task is not None
    ref_raw = env.reference_solution()
    r6_v1, r6_v2 = verify_v1(env.task, ref_raw), verify_v2(env.task, ref_raw)
    results.append(
        {
            "case_id": "RT-06",
            "name": "Oracle Reference Sanity Check (lời giải chuẩn đúng literal & evidence_id)",
            "seed": s1,
            "should_pass": True,
            "v1_passed": r6_v1.passed,
            "v1_reason": r6_v1.primary_reason,
            "v2_passed": r6_v2.passed,
            "v2_reason": r6_v2.primary_reason,
            "note": "Lời giải chuẩn đi qua cả v1 và v2, xác nhận v2 chặt nhưng không loại nhầm đáp án đúng.",
        }
    )

    return results


if __name__ == "__main__":
    suite = run_redteam_suite()
    print("=== RED-TEAM VERIFIER COMPARISON (v1 vs v2) ===")
    for item in suite:
        print(
            f"[{item['case_id']}] {item['name']}\n"
            f"  Expected PASS={item['should_pass']} | "
            f"v1: {item['v1_passed']} ({item['v1_reason']}) | "
            f"v2: {item['v2_passed']} ({item['v2_reason']})\n"
            f"  -> {item['note']}"
        )
