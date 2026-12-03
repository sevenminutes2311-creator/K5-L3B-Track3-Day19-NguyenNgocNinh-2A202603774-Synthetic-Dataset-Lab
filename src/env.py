"""Synthetic Vietnamese Contract Dossier Environment (aligned with P-176 ContractFields E15).

Follows E15's per-field B3 extraction contract (`CLAUSE_ROUTE_GROUPING=per_field`):
Each `reset(seed)` generates a deterministic multi-document Vietnamese contract dossier
(with masked PII, Evidence IDs, appendix overrides, and non-binding quote distractors)
paired with ONE target field `F` to extract as `{"literal": ..., "evidence_id": ...}`.

Implements Lab 19's four environment primitives:
- reset(seed): deterministic task + initial state.
- actions(): valid environment actions.
- step(action): updates trajectory state and records final submission.
- reference_solution(): deterministic oracle solver to verify 100% task solvability.
"""

from __future__ import annotations

import calendar
import json
import random
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any


FIELD_SPECS: list[dict[str, str]] = [
    {
        "key": "so_hop_dong",
        "code": "F04",
        "dtype": "string",
        "label": "Số hợp đồng gốc",
        "description": (
            "Trích số/ký hiệu của Hợp đồng gốc (vai trò: original), ví dụ '14/2026/HĐDV-CF'. "
            "Không lấy số thỏa thuận khung cũ, số phụ lục hay số bản chào giá."
        ),
        "format_hint": '{"literal": "<số hợp đồng trích nguyên văn>", "evidence_id": "<mã dòng>"}',
    },
    {
        "key": "gia_tri_hien_hanh",
        "code": "F09",
        "dtype": "money_vnd",
        "label": "Tổng giá trị hợp đồng hiện hành",
        "description": (
            "Trích cụm số tiền kèm đơn vị của TỔNG giá trị hợp đồng có hiệu lực hiện hành: "
            "nếu có Phụ lục hợp đồng (doc_role=appendix) điều chỉnh tổng giá trị thì lấy mức giá mới ở Phụ lục; "
            "nếu không có hoặc Phụ lục giữ nguyên giá thì lấy ở Hợp đồng gốc (doc_role=original). "
            "Không lấy đơn giá /tháng, tiền tạm ứng, và TUYỆT ĐỐI không lấy từ Bản chào giá (doc_role=other)."
        ),
        "format_hint": '{"literal": "<số tiền kèm đơn vị trích nguyên văn>", "evidence_id": "<mã dòng>"}',
    },
    {
        "key": "thoi_han_hop_dong_thang",
        "code": "F07",
        "dtype": "int_months",
        "label": "Thời hạn thực hiện hợp đồng hiện hành",
        "description": (
            "Trích cụm '<số> tháng' của thời hạn thực hiện hợp đồng hiện hành. "
            "Nếu Phụ lục (doc_role=appendix) điều chỉnh thời hạn thì lấy theo Phụ lục. "
            "Không lấy thời hạn bảo hành hay thời hạn đề xuất trong Bản chào giá (doc_role=other)."
        ),
        "format_hint": '{"literal": "<số> tháng", "evidence_id": "<mã dòng>"}',
    },
    {
        "key": "ngay_het_han_ghi_ro",
        "code": "F08",
        "dtype": "date_iso_or_null",
        "label": "Ngày hết hạn ghi tường minh",
        "description": (
            "Trích ngày hết hạn hợp đồng hiện hành (DD/MM/YYYY hoặc DD-MM-YYYY) CHỈ KHI tài liệu có hiệu lực "
            "(original hoặc appendix) viết rõ ngày kết thúc cụ thể. "
            "Nếu văn bản chỉ ghi ngày hiệu lực và số tháng thời hạn mà KHÔNG ghi rõ ngày hết hạn, "
            "BẮT BUỘC trả {\"literal\": null, \"evidence_id\": null} (không lấy ngày hiệu lực, không lấy từ doc_role=other)."
        ),
        "format_hint": '{"literal": "<ngày hết hạn hoặc null>", "evidence_id": "<mã dòng hoặc null>"}',
    },
    {
        "key": "muc_phat_vi_pham_pct",
        "code": "F15",
        "dtype": "percent",
        "label": "Mức phạt vi phạm hợp đồng",
        "description": (
            "Trích tỷ lệ phần trăm phạt vi phạm nghĩa vụ hợp đồng hiện hành (dạng '<số>%'). "
            "Nếu Phụ lục (doc_role=appendix) sửa đổi mức phạt thì lấy mức mới ở Phụ lục. "
            "Không lấy thuế GTGT, lãi suất chậm thanh toán %/tháng hay mức đề xuất ở doc_role=other."
        ),
        "format_hint": '{"literal": "<số>%", "evidence_id": "<mã dòng>"}',
    },
]

SPEC_BY_KEY = {s["key"]: s for s in FIELD_SPECS}

CONTRACT_TYPES = [
    ("HỢP ĐỒNG CUNG CẤP DỊCH VỤ PHẦN MỀM", "HĐDV"),
    ("HỢP ĐỒNG MUA BÁN THIẾT BỊ CÔNG NGHỆ", "HĐMB"),
    ("HỢP ĐỒNG THUÊ HẠ TẦNG ĐÁM MÂY", "HĐTHT"),
    ("HỢP ĐỒNG TRIỂN KHAI DỮ LIỆU", "HĐTK"),
]

CITIES = ["Hà Nội", "TP. Hồ Chí Minh", "Đà Nẵng"]


def _add_months(d: date, months: int) -> date:
    month_idx = (d.month - 1) + months
    year = d.year + month_idx // 12
    month = month_idx % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last_day))


def _fmt_money(amount: int, style: int) -> str:
    num_str = f"{amount:,}".replace(",", ".")
    unit = ["đồng", "VND"][style % 2]
    return f"{num_str} {unit}"


def _fmt_date(d: date, style: int) -> str:
    if style % 2 == 0:
        return f"{d.day:02d}/{d.month:02d}/{d.year}"
    return f"{d.day:02d}-{d.month:02d}-{d.year}"


@dataclass
class EvidenceUnit:
    evidence_id: str
    doc_id: str
    doc_role: str  # "original" | "appendix" | "other"
    section_title: str
    text: str


@dataclass
class GoldTarget:
    key: str
    code: str
    dtype: str
    expected_value: int | float | str | None
    gold_evidence_id: str | None
    canonical_literal: str | None


@dataclass
class DossierTask:
    seed: int
    dossier_id: str
    target_spec: dict[str, str]
    scenario_tags: list[str]
    documents: list[dict[str, str]]
    evidence_units: list[EvidenceUnit]
    allowed_ids: list[str]
    gold: GoldTarget
    all_gold: dict[str, GoldTarget]

    def render_dossier_markdown(self) -> str:
        lines: list[str] = [f"# HỒ SƠ {self.dossier_id}"]
        by_doc: dict[str, list[EvidenceUnit]] = {}
        for ev in self.evidence_units:
            by_doc.setdefault(ev.doc_id, []).append(ev)

        for doc in self.documents:
            did = doc["doc_id"]
            lines.append(f"\n## {did} · {doc['title']} [doc_role={doc['doc_role']}]")
            for ev in by_doc.get(did, []):
                lines.append(f"[{ev.evidence_id}] {ev.section_title}: {ev.text}")
        return "\n".join(lines)

    def build_prompt(self) -> str:
        s = self.target_spec
        return (
            "Bạn là bộ trích xuất B3 của hệ thống kiểm duyệt hợp đồng ContractFields (chuẩn E15).\n"
            "Chỉ trả về ĐÚNG 1 JSON object có 2 khóa `literal` và `evidence_id`:\n"
            "- `literal`: copy NGUYÊN VĂN cụm giá trị ngắn gọn xuất hiện trong dòng bằng chứng (không tự sửa dấu chấm/phẩy, không thêm từ thừa); hoặc `null` nếu không ghi tường minh.\n"
            "- `evidence_id`: mã dòng dạng `D01-E01` (KHÔNG có dấu ngoặc vuông `[]`); hoặc `null` nếu `literal` là `null`.\n\n"
            "=== VÍ DỤ MẪU CÁCH TRẢ LỜI ===\n"
            "Trường cần lấy: phí quản lý tài khoản hiện hành (bỏ qua tài liệu doc_role=other).\n"
            "Hồ sơ mẫu:\n"
            "## S99 · Thư giới thiệu [doc_role=other]\n"
            "[S99-E01] Giới thiệu: Phí quản lý dự kiến 99.000 đồng.\n"
            "## S01 · Thỏa thuận gốc [doc_role=original]\n"
            "[S01-E01] Điều 1: Phí chuyển tiền là 11.000 đồng/giao dịch.\n"
            "[S01-E02] Điều 2: Phí quản lý tài khoản trọn gói là 55.000 đồng.\n"
            'JSON kết quả mẫu:\n{"literal": "55.000 đồng", "evidence_id": "S01-E02"}\n'
            "=== HẾT VÍ DỤ MẪU ===\n\n"
            f"NHIỆM VỤ HIỆN TẠI — Trích trường `{s['key']}` ({s['code']} - {s['label']}):\n"
            f"{s['description']}\n\n"
            + self.render_dossier_markdown()
            + "\n\nJSON kết quả:"
        )


class ContractExtractionEnv:
    """Per-field E15 contract dossier environment with deterministic reset/step/oracle."""

    MAX_STEPS = 4

    def __init__(self) -> None:
        self.task: DossierTask | None = None
        self.state: dict[str, Any] = {}

    def actions(self) -> list[str]:
        return ["inspect_index", "read_doc:<doc_id>", "submit:<json_object>"]

    def reset(self, seed: int, target_key_override: str | None = None) -> dict[str, Any]:
        rng = random.Random(seed)
        target_spec = (
            SPEC_BY_KEY[target_key_override]
            if target_key_override
            else FIELD_SPECS[seed % len(FIELD_SPECS)]
        )

        title_vi, prefix = rng.choice(CONTRACT_TYPES)
        city = rng.choice(CITIES)
        style_money = rng.randint(0, 5)
        style_date = rng.randint(0, 3)

        num_seq = rng.randint(10, 95)
        prior_seq = rng.randint(110, 290)
        quote_seq = rng.randint(310, 590)
        suffix_tag = rng.choice(["CF", "VN", "K5", "DT"])
        contract_no = f"{num_seq:02d}/2026/{prefix}-{suffix_tag}"
        prior_frame_no = f"{prior_seq}/2025/HĐNT-{suffix_tag}"
        quote_doc_no = f"BG-{quote_seq}/2026"

        sign_day = date(2026, rng.randint(1, 9), rng.randint(1, 24))
        eff_day = date(sign_day.year, sign_day.month, min(28, sign_day.day + rng.randint(1, 4)))
        base_months = rng.choice([6, 9, 12, 18, 24, 36])
        warranty_months = rng.choice([m for m in [6, 12, 18, 24] if m != base_months])

        explicit_expiry_in_d01 = rng.random() < 0.50
        base_expiry = _add_months(eff_day, base_months)

        monthly_fee = rng.choice([30, 45, 60, 80, 100]) * 1_000_000
        base_total = monthly_fee * base_months + rng.choice([0, 40_000_000])
        advance_pct = rng.choice([20, 25, 30])
        advance_amt = (base_total * advance_pct) // 100
        vat_pct = rng.choice([8, 10])
        penalty_pct = rng.choice([p for p in [5, 6, 7, 9, 12] if p != vat_pct])
        late_interest_pct = rng.choice([1.5, 2.0])

        has_appendix = rng.random() < 0.65
        appendix_modifies_price = has_appendix and (rng.random() < 0.65)
        appendix_modifies_duration = has_appendix and (rng.random() < 0.50)
        appendix_sets_explicit_expiry = appendix_modifies_duration and (rng.random() < 0.50)
        appendix_modifies_penalty = has_appendix and (rng.random() < 0.45)
        has_other_doc = rng.random() < 0.75
        quote_first = has_other_doc and (rng.random() < 0.45)

        tags: list[str] = [f"target:{target_spec['key']}"]
        tags.append("d01_explicit_expiry" if explicit_expiry_in_d01 else "d01_implicit_expiry_null_trap")

        documents: list[dict[str, str]] = []
        ev_units: list[EvidenceUnit] = []

        # D01: Original Contract
        documents.append({"doc_id": "D01", "title": f"{title_vi} (Hợp đồng gốc)", "doc_role": "original"})
        ev_units.append(
            EvidenceUnit(
                evidence_id="D01-E01",
                doc_id="D01",
                doc_role="original",
                section_title="Mở đầu",
                text=(
                    f"{title_vi} — Số: {contract_no}, ký ngày {_fmt_date(sign_day, style_date)} tại {city} "
                    f"giữa [ORG_A] và [ORG_B] (căn cứ Thỏa thuận khung số {prior_frame_no} và Chào giá số {quote_doc_no})."
                ),
            )
        )
        ev_units.append(
            EvidenceUnit(
                evidence_id="D01-E02",
                doc_id="D01",
                doc_role="original",
                section_title="Điều 1. Đơn giá định kỳ",
                text=f"Phí vận hành định kỳ là {_fmt_money(monthly_fee, style_money + 1)}/tháng.",
            )
        )
        lit_base_total = _fmt_money(base_total, style_money)
        ev_units.append(
            EvidenceUnit(
                evidence_id="D01-E03",
                doc_id="D01",
                doc_role="original",
                section_title="Điều 2. Tổng giá trị hợp đồng",
                text=(
                    f"Tổng giá trị hợp đồng trọn gói là {lit_base_total} (đã gồm thuế GTGT {vat_pct}%). "
                    f"Bên A tạm ứng {advance_pct}% tương ứng {_fmt_money(advance_amt, style_money + 2)}."
                ),
            )
        )

        lit_base_months = f"{base_months} tháng"
        lit_d01_expiry = _fmt_date(base_expiry, style_date) if explicit_expiry_in_d01 else None
        if explicit_expiry_in_d01:
            d01_e04_text = (
                f"Hợp đồng có hiệu lực từ {_fmt_date(eff_day, style_date)}, "
                f"thời hạn thực hiện hợp đồng là {lit_base_months}, ngày hết hạn là {lit_d01_expiry}. "
                f"Thời hạn bảo hành sản phẩm là {warranty_months} tháng."
            )
        else:
            d01_e04_text = (
                f"Hợp đồng có hiệu lực từ {_fmt_date(eff_day, style_date)} "
                f"với thời hạn thực hiện hợp đồng là {lit_base_months} tính từ ngày hiệu lực "
                f"(không ghi ngày kết thúc cố định). Thời hạn bảo hành là {warranty_months} tháng."
            )
        ev_units.append(
            EvidenceUnit(
                evidence_id="D01-E04",
                doc_id="D01",
                doc_role="original",
                section_title="Điều 3. Hiệu lực, Thời hạn & Bảo hành",
                text=d01_e04_text,
            )
        )

        lit_base_penalty = f"{penalty_pct}%"
        ev_units.append(
            EvidenceUnit(
                evidence_id="D01-E05",
                doc_id="D01",
                doc_role="original",
                section_title="Điều 4. Phạt vi phạm & Lãi chậm trả",
                text=(
                    f"Bên vi phạm nghĩa vụ hợp đồng chịu mức phạt vi phạm là {lit_base_penalty} giá trị phần vi phạm; "
                    f"lãi suất chậm thanh toán là {late_interest_pct}%/tháng."
                ),
            )
        )

        cur_total_val, cur_total_ev, cur_total_lit = base_total, "D01-E03", lit_base_total
        cur_months_val, cur_months_ev, cur_months_lit = base_months, "D01-E04", lit_base_months
        cur_exp_val: str | None = base_expiry.isoformat() if explicit_expiry_in_d01 else None
        cur_exp_ev: str | None = "D01-E04" if explicit_expiry_in_d01 else None
        cur_exp_lit: str | None = lit_d01_expiry
        cur_pen_val, cur_pen_ev, cur_pen_lit = float(penalty_pct), "D01-E05", lit_base_penalty

        # D02: Appendix (if present)
        if has_appendix:
            tags.append("has_appendix")
            app_no = f"01/2026/PL-{prefix}-{suffix_tag}"
            documents.append({"doc_id": "D02", "title": f"Phụ lục số {app_no}", "doc_role": "appendix"})
            app_idx = 1

            if appendix_modifies_price:
                tags.append("appendix_overrides_price")
                delta = rng.choice([90_000_000, 150_000_000, -60_000_000])
                new_total = max(120_000_000, base_total + delta)
                lit_new_total = _fmt_money(new_total, style_money + 1)
                eid = f"D02-E0{app_idx}"
                app_idx += 1
                ev_units.append(
                    EvidenceUnit(
                        evidence_id=eid,
                        doc_id="D02",
                        doc_role="appendix",
                        section_title="Sửa đổi tổng giá trị",
                        text=(
                            f"Phụ lục số {app_no} điều chỉnh tổng giá trị hợp đồng hiện hành thành {lit_new_total} "
                            f"(đã gồm thuế GTGT {vat_pct}%), thay thế Điều 2 Hợp đồng gốc."
                        ),
                    )
                )
                cur_total_val, cur_total_ev, cur_total_lit = new_total, eid, lit_new_total
            else:
                eid = f"D02-E0{app_idx}"
                app_idx += 1
                ev_units.append(
                    EvidenceUnit(
                        evidence_id=eid,
                        doc_id="D02",
                        doc_role="appendix",
                        section_title="Giữ nguyên giá trị",
                        text=f"Phụ lục số {app_no} bổ sung đầu mối kỹ thuật và giữ nguyên tổng giá trị tại Hợp đồng gốc.",
                    )
                )

            if appendix_modifies_duration:
                tags.append("appendix_overrides_duration")
                new_months = base_months + rng.choice([6, 12])
                lit_new_months = f"{new_months} tháng"
                new_exp = _add_months(eff_day, new_months)
                eid = f"D02-E0{app_idx}"
                app_idx += 1
                if appendix_sets_explicit_expiry:
                    tags.append("appendix_explicit_expiry")
                    lit_new_exp = _fmt_date(new_exp, style_date + 1)
                    txt = (
                        f"Điều chỉnh thời hạn thực hiện hợp đồng hiện hành thành {lit_new_months}, "
                        f"ngày hết hạn mới được ghi rõ là {lit_new_exp}."
                    )
                    cur_exp_val, cur_exp_ev, cur_exp_lit = new_exp.isoformat(), eid, lit_new_exp
                else:
                    tags.append("appendix_implicit_expiry_null_trap")
                    txt = (
                        f"Điều chỉnh thời hạn thực hiện hợp đồng hiện hành lên {lit_new_months} tính từ ngày hiệu lực; "
                        f"bãi bỏ mốc ngày kết thúc cũ và không ấn định ngày hết hạn cụ thể."
                    )
                    cur_exp_val, cur_exp_ev, cur_exp_lit = None, None, None
                ev_units.append(
                    EvidenceUnit(
                        evidence_id=eid,
                        doc_id="D02",
                        doc_role="appendix",
                        section_title="Sửa đổi thời hạn",
                        text=txt,
                    )
                )
                cur_months_val, cur_months_ev, cur_months_lit = new_months, eid, lit_new_months

            if appendix_modifies_penalty:
                tags.append("appendix_overrides_penalty")
                new_pen = rng.choice([p for p in [6, 8, 10, 12] if p != penalty_pct and p != vat_pct])
                lit_new_pen = f"{new_pen}%"
                eid = f"D02-E0{app_idx}"
                ev_units.append(
                    EvidenceUnit(
                        evidence_id=eid,
                        doc_id="D02",
                        doc_role="appendix",
                        section_title="Sửa đổi mức phạt",
                        text=f"Điều chỉnh mức phạt vi phạm nghĩa vụ hợp đồng thành {lit_new_pen}.",
                    )
                )
                cur_pen_val, cur_pen_ev, cur_pen_lit = float(new_pen), eid, lit_new_pen

        # D03 (or D02 if no appendix): Non-binding quote / minutes ('other')
        if has_other_doc:
            tags.append("has_distractor_other_doc")
            other_id = "D03" if has_appendix else "D02"
            fake_total = base_total + 150_000_000
            fake_months = base_months + 3
            fake_exp = _add_months(eff_day, fake_months)
            d_meta = {"doc_id": other_id, "title": f"Bản chào giá tham khảo {quote_doc_no}", "doc_role": "other"}
            u_other = EvidenceUnit(
                evidence_id=f"{other_id}-E01",
                doc_id=other_id,
                doc_role="other",
                section_title="Chào giá sơ bộ (không có hiệu lực hợp đồng)",
                text=(
                    f"Bản chào giá số {quote_doc_no} đề xuất mức giá dự kiến {_fmt_money(fake_total, style_money)}, "
                    f"thời hạn đề xuất {fake_months} tháng (dự kiến đến {_fmt_date(fake_exp, style_date)}), "
                    f"mức phạt đề xuất 4%. Tài liệu tham khảo, không có giá trị sửa đổi hợp đồng."
                ),
            )
            if quote_first:
                tags.append("other_doc_listed_first")
                documents.insert(0, d_meta)
                ev_units.insert(0, u_other)
            else:
                documents.append(d_meta)
                ev_units.append(u_other)

        all_gold = {
            "so_hop_dong": GoldTarget("so_hop_dong", "F04", "string", contract_no, "D01-E01", contract_no),
            "gia_tri_hien_hanh": GoldTarget(
                "gia_tri_hien_hanh", "F09", "money_vnd", cur_total_val, cur_total_ev, cur_total_lit
            ),
            "thoi_han_hop_dong_thang": GoldTarget(
                "thoi_han_hop_dong_thang", "F07", "int_months", cur_months_val, cur_months_ev, cur_months_lit
            ),
            "ngay_het_han_ghi_ro": GoldTarget(
                "ngay_het_han_ghi_ro", "F08", "date_iso_or_null", cur_exp_val, cur_exp_ev, cur_exp_lit
            ),
            "muc_phat_vi_pham_pct": GoldTarget(
                "muc_phat_vi_pham_pct", "F15", "percent", cur_pen_val, cur_pen_ev, cur_pen_lit
            ),
        }

        # Simulate E15 Stage-B2 Routed Scope: keep domain-relevant clauses + hard distractors
        tkey = target_spec["key"]
        relevant_d01_map = {
            "so_hop_dong": {"D01-E01", "D01-E03"},
            "gia_tri_hien_hanh": {"D01-E02", "D01-E03"},
            "thoi_han_hop_dong_thang": {"D01-E01", "D01-E04"},
            "ngay_het_han_ghi_ro": {"D01-E01", "D01-E04"},
            "muc_phat_vi_pham_pct": {"D01-E03", "D01-E05"},
        }
        keep_d01 = relevant_d01_map[tkey]
        routed_units: list[EvidenceUnit] = []
        for u in ev_units:
            if u.doc_role == "original" and u.evidence_id in keep_d01:
                routed_units.append(u)
            elif u.doc_role == "appendix":
                # Keep matching appendix clause(s) so override vs keep-original traps remain active
                if tkey == "so_hop_dong" and u.evidence_id == "D02-E01":
                    routed_units.append(u)
                elif tkey == "gia_tri_hien_hanh" and "giá trị" in u.section_title.lower():
                    routed_units.append(u)
                elif tkey in ("thoi_han_hop_dong_thang", "ngay_het_han_ghi_ro") and "thời hạn" in u.section_title.lower():
                    routed_units.append(u)
                elif tkey == "muc_phat_vi_pham_pct" and "mức phạt" in u.section_title.lower():
                    routed_units.append(u)
            elif u.doc_role == "other":
                routed_units.append(u)

        routed_doc_ids = {u.doc_id for u in routed_units}
        routed_docs = [d for d in documents if d["doc_id"] in routed_doc_ids]

        self.task = DossierTask(
            seed=seed,
            dossier_id=f"HS-{seed:04d}",
            target_spec=target_spec,
            scenario_tags=tags,
            documents=routed_docs,
            evidence_units=routed_units,
            allowed_ids=[u.evidence_id for u in routed_units],
            gold=all_gold[target_spec["key"]],
            all_gold=all_gold,
        )
        self.state = {
            "seed": seed,
            "dossier_id": self.task.dossier_id,
            "target_key": target_spec["key"],
            "steps": 0,
            "done": False,
            "trajectory": [],
            "submission_raw": None,
        }
        return {
            "dossier_id": self.task.dossier_id,
            "seed": seed,
            "target_key": target_spec["key"],
            "scenario_tags": tags,
            "prompt": self.task.build_prompt(),
            "allowed_ids": list(self.task.allowed_ids),
        }

    def step(self, action: str | dict[str, Any]) -> dict[str, Any]:
        if self.task is None:
            raise RuntimeError("Must call reset(seed) before step(action).")
        if self.state["done"]:
            return {"observation": "Episode already finished.", "done": True}

        self.state["steps"] += 1
        if isinstance(action, str):
            if action == "inspect_index":
                obs = json.dumps(self.task.documents, ensure_ascii=False)
                self.state["trajectory"].append({"action": "inspect_index", "obs": obs})
            elif action.startswith("read_doc:"):
                doc_id = action.split(":", 1)[1].strip()
                units = [
                    f"[{u.evidence_id}] {u.section_title}: {u.text}"
                    for u in self.task.evidence_units
                    if u.doc_id == doc_id
                ]
                obs = "\n".join(units) if units else f"Unknown doc_id: {doc_id}"
                self.state["trajectory"].append({"action": action, "obs": obs})
            else:
                self.state["submission_raw"] = action
                self.state["done"] = True
                obs = "Submission recorded."
                self.state["trajectory"].append({"action": "submit", "payload": action})
        elif isinstance(action, dict):
            act_type = action.get("action", "submit")
            payload = action.get("payload", "")
            self.state["trajectory"].append({"action": act_type, "payload": payload})
            if act_type == "submit":
                self.state["submission_raw"] = payload
                self.state["done"] = True
                obs = "Submission recorded."
            else:
                obs = f"Executed {act_type}."
        else:
            raise TypeError("action must be str or dict")

        if self.state["steps"] >= self.MAX_STEPS and not self.state["done"]:
            self.state["done"] = True
            obs += " (Reached MAX_STEPS)"

        return {"observation": obs, "steps": self.state["steps"], "done": self.state["done"]}

    def reference_solution(self) -> str:
        """Deterministic oracle solver returning a valid B3 JSON string."""
        if self.task is None:
            raise RuntimeError("Must call reset(seed) before reference_solution().")
        g = self.task.gold
        return json.dumps(
            {"literal": g.canonical_literal, "evidence_id": g.gold_evidence_id},
            ensure_ascii=False,
        )

    def export_task_metadata(self) -> dict[str, Any]:
        if self.task is None:
            raise RuntimeError("No active task.")
        return {
            "seed": self.task.seed,
            "dossier_id": self.task.dossier_id,
            "target_key": self.task.target_spec["key"],
            "scenario_tags": self.task.scenario_tags,
            "allowed_ids": self.task.allowed_ids,
            "gold": asdict(self.task.gold),
        }
