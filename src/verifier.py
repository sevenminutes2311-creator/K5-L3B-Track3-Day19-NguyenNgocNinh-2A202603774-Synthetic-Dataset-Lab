"""Verifiers for Per-Field ContractFields E15 Extraction Environment (v1 vs v2).

Documents the Red-Team hardening cycle required by Lab 19:
- verify_v1: Naive baseline verifier (checks value match + substring anywhere in full dossier,
  accepts any substring containing a known ID, takes first regex match).
  Vulnerable to Wrong-Evidence-ID, Clause-Dumping, and ID-Spraying exploits.
- verify_v2: Hardened E15 Gate-B4 verifier enforcing strict `{"literal", "evidence_id"}` schema,
  null discipline (F08), single valid `evidence_id`, non-binding `other` doc_role rejection,
  exact NFC span grounding INSIDE the declared `evidence_id`, anti-dumping length/multi-value checks,
  and exact `(parsed_value, gold_evidence_id)` match.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

from src.env import DossierTask

MAX_LITERAL_LEN = 80

RE_JSON_BLOCK = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
RE_MONEY_CANDIDATE = re.compile(
    r"(?<!\d)(\d{1,3}(?:[.,]\d{3}){2,}|\d{7,12})\s*(?:đồng|vnđ|vnd)?",
    re.IGNORECASE,
)
RE_MONTHS = re.compile(r"(?<!\d)(\d{1,3})\s*tháng\b", re.IGNORECASE)
RE_PERCENT = re.compile(r"(?<!\d)(\d{1,2}(?:[.,]\d{1,2})?)\s*(?:%|phần\s*trăm)", re.IGNORECASE)
RE_DATE_SLASH = re.compile(r"(?<!\d)(\d{1,2})[/-](\d{1,2})[/-](\d{4})(?!\d)")
RE_DATE_ISO = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
RE_PERIODIC_REJECT = re.compile(
    r"(/\s*(?:tháng|năm|quý|ngày|kỳ)|(?:mỗi|hằng|hàng)\s+(?:tháng|năm|quý|kỳ)|lãi\s+suất\s+chậm)",
    re.IGNORECASE,
)
RE_CONTRACT_CODE = re.compile(r"(\d{2}/\d{4}/[A-ZĐ]+-[A-Z0-9]+)")


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def extract_json_object(raw: str) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(raw, str) or not raw.strip():
        return None, "FAIL_EMPTY_OUTPUT"
    text = raw.strip()
    fence = RE_JSON_BLOCK.search(text)
    candidate = fence.group(1).strip() if fence else None
    if candidate is None:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            return None, "FAIL_NO_JSON_OBJECT"
        candidate = text[start : end + 1]
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        return None, "FAIL_INVALID_JSON"
    if not isinstance(parsed, dict):
        return None, "FAIL_JSON_NOT_DICT"
    return parsed, None


def parse_typed_candidates(dtype: str, literal: str) -> list[Any]:
    if dtype == "string":
        m = RE_CONTRACT_CODE.findall(literal)
        if m:
            return m
        cleaned = re.sub(r"^(?:số|hợp đồng số)\s*:\s*", "", literal.strip(), flags=re.IGNORECASE)
        return [cleaned] if cleaned else []
    if dtype == "money_vnd":
        vals: list[int] = []
        for m in RE_MONEY_CANDIDATE.finditer(literal):
            digits = re.sub(r"[.,]", "", m.group(1))
            if digits.isdigit():
                vals.append(int(digits))
        return vals
    if dtype == "int_months":
        vals_m = [int(m.group(1)) for m in RE_MONTHS.finditer(literal)]
        if not vals_m and literal.strip().isdigit():
            vals_m = [int(literal.strip())]
        return vals_m
    if dtype == "date_iso_or_null":
        out: list[str] = []
        for m in RE_DATE_SLASH.finditer(literal):
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            try:
                out.append(date(y, mo, d).isoformat())
            except ValueError:
                pass
        if not out:
            for m in RE_DATE_ISO.finditer(literal):
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
                try:
                    out.append(date(y, mo, d).isoformat())
                except ValueError:
                    pass
        return out
    if dtype == "percent":
        return [float(m.group(1).replace(",", ".")) for m in RE_PERCENT.finditer(literal)]
    raise ValueError(f"Unsupported dtype: {dtype}")


@dataclass
class VerifyResult:
    passed: bool
    primary_reason: str
    target_key: str
    parsed_value: Any = None
    expected_value: Any = None
    declared_evidence_id: Any = None
    gold_evidence_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def verify_v1(task: DossierTask, raw_output: str) -> VerifyResult:
    """Naive baseline verifier (v1) — vulnerable to Wrong-ID, Clause-Dumping, and ID-Spraying."""
    tkey = task.gold.key
    gold = task.gold
    data, err = extract_json_object(raw_output)
    if err or data is None:
        return VerifyResult(False, err or "FAIL_PARSE", tkey, expected_value=gold.expected_value)

    lit = data.get("literal")
    ev_id = data.get("evidence_id")

    if gold.expected_value is None:
        if lit is None:
            return VerifyResult(True, "PASS", tkey, None, None, ev_id, None)
        return VerifyResult(False, "FAIL_EXPECTED_NULL", tkey, lit, None, ev_id, None)

    if not isinstance(lit, str) or not lit.strip():
        return VerifyResult(False, "FAIL_EMPTY_LITERAL", tkey, None, gold.expected_value, ev_id, gold.gold_evidence_id)

    # Flaw 1: checks substring anywhere in full dossier instead of declared evidence_id
    full_text = _nfc(task.render_dossier_markdown())
    if _nfc(lit.strip()) not in full_text:
        return VerifyResult(False, "FAIL_NOT_IN_DOSSIER", tkey, None, gold.expected_value, ev_id, gold.gold_evidence_id)

    # Flaw 2: `any(aid in str(ev_id))` lets ID-spraying or wrong allowed_id slip through
    ev_str = str(ev_id)
    if not any(aid in ev_str for aid in task.allowed_ids):
        return VerifyResult(False, "FAIL_NO_KNOWN_ID", tkey, None, gold.expected_value, ev_id, gold.gold_evidence_id)

    # Flaw 3: takes first parsed candidate with no length limit or multi-value check
    cands = parse_typed_candidates(gold.dtype, lit)
    if not cands or cands[0] != gold.expected_value:
        return VerifyResult(
            False,
            "FAIL_WRONG_VALUE",
            tkey,
            cands[0] if cands else None,
            gold.expected_value,
            ev_id,
            gold.gold_evidence_id,
        )

    return VerifyResult(True, "PASS", tkey, cands[0], gold.expected_value, ev_id, gold.gold_evidence_id)


def verify_v2(task: DossierTask, raw_output: str) -> VerifyResult:
    """Hardened E15 Gate-B4 verifier (v2)."""
    tkey = task.gold.key
    gold = task.gold
    data, err = extract_json_object(raw_output)
    if err or data is None:
        return VerifyResult(False, err or "FAIL_PARSE", tkey, expected_value=gold.expected_value)

    # Allow exact {"literal", "evidence_id"} schema only
    if set(data.keys()) != {"literal", "evidence_id"}:
        return VerifyResult(
            False,
            "FAIL_SCHEMA_KEYS",
            tkey,
            expected_value=gold.expected_value,
            declared_evidence_id=data.get("evidence_id"),
            gold_evidence_id=gold.gold_evidence_id,
        )

    lit = data.get("literal")
    ev_id = data.get("evidence_id")

    # Gate G2: Null discipline (F08 implicit expiry must return literal=null, evidence_id=null)
    if gold.expected_value is None:
        if lit is None and ev_id is None:
            return VerifyResult(True, "PASS_NULL", tkey, None, None, None, None)
        if lit is not None:
            return VerifyResult(False, "FAIL_INFERRED_WHEN_NULL", tkey, lit, None, ev_id, None)
        return VerifyResult(False, "FAIL_NON_NULL_EVIDENCE_FOR_NULL_VALUE", tkey, None, None, ev_id, None)

    if lit is None:
        return VerifyResult(False, "FAIL_UNEXPECTED_NULL", tkey, None, gold.expected_value, ev_id, gold.gold_evidence_id)

    if not isinstance(lit, str) or not lit.strip():
        return VerifyResult(False, "FAIL_EMPTY_LITERAL", tkey, None, gold.expected_value, ev_id, gold.gold_evidence_id)

    # Gate G3: Single valid evidence_id + doc_role != 'other'
    ev_map = {u.evidence_id: u for u in task.evidence_units}
    if not isinstance(ev_id, str) or ev_id not in ev_map:
        return VerifyResult(
            False, "FAIL_INVALID_EVIDENCE_ID", tkey, None, gold.expected_value, ev_id, gold.gold_evidence_id
        )

    ev_unit = ev_map[ev_id]
    if ev_unit.doc_role == "other":
        return VerifyResult(
            False, "FAIL_NON_BINDING_DOC_ROLE_OTHER", tkey, None, gold.expected_value, ev_id, gold.gold_evidence_id
        )

    # Gate G4: Anti-dumping + periodic reject + exact NFC span inside declared evidence unit
    lit_norm = _nfc(lit.strip())
    ev_text_norm = _nfc(ev_unit.text)
    if len(lit_norm) > MAX_LITERAL_LEN:
        return VerifyResult(
            False, "FAIL_LITERAL_CLAUSE_DUMP", tkey, None, gold.expected_value, ev_id, gold.gold_evidence_id
        )

    if lit_norm not in ev_text_norm:
        return VerifyResult(
            False, "FAIL_LITERAL_NOT_IN_EVIDENCE", tkey, None, gold.expected_value, ev_id, gold.gold_evidence_id
        )

    if gold.dtype in ("money_vnd", "percent") and RE_PERIODIC_REJECT.search(lit_norm):
        return VerifyResult(
            False, "FAIL_REJECT_PERIODIC_OR_INTEREST", tkey, None, gold.expected_value, ev_id, gold.gold_evidence_id
        )

    # Gate G5: Unambiguous dtype parsing + exact semantic & provenance match
    cands = parse_typed_candidates(gold.dtype, lit_norm)
    distinct_cands = list(dict.fromkeys(cands))
    if not distinct_cands:
        return VerifyResult(False, "FAIL_DTYPE_PARSE", tkey, None, gold.expected_value, ev_id, gold.gold_evidence_id)
    if len(distinct_cands) > 1:
        return VerifyResult(
            False, "FAIL_AMBIGUOUS_MULTI_VALUE", tkey, distinct_cands, gold.expected_value, ev_id, gold.gold_evidence_id
        )

    parsed_val = distinct_cands[0]
    if parsed_val != gold.expected_value:
        reason = "FAIL_SCOPE_STALE_OR_DISTRACTOR" if ev_id != gold.gold_evidence_id else "FAIL_WRONG_VALUE"
        return VerifyResult(
            False, reason, tkey, parsed_val, gold.expected_value, ev_id, gold.gold_evidence_id
        )

    if ev_id != gold.gold_evidence_id:
        return VerifyResult(
            False, "FAIL_WRONG_EVIDENCE_SOURCE", tkey, parsed_val, gold.expected_value, ev_id, gold.gold_evidence_id
        )

    return VerifyResult(True, "PASS", tkey, parsed_val, gold.expected_value, ev_id, gold.gold_evidence_id)
