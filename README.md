# LAB 19 · Synthetic Dataset Trích Xuất Hợp Đồng Chuẩn E15 (`ContractFields`)

> **Sinh viên thực hiện:** Nguyễn Ngọc Ninh (`2A202603774`) · Lớp `L3B` · Track 3  
> **Liên kết đề tài dự án Build Phase:** Nhóm `P-176` (*ContractFields · IDP-14*) — trích xuất thông tin có bằng chứng (grounded extraction) từ hồ sơ hợp đồng tiếng Việt nhiều tài liệu.  
> **Tài liệu hướng dẫn gốc của Lab:** [`guide/index.html`](guide/index.html) · Tiêu chí chấm: [`RUBRIC.md`](RUBRIC.md) · Thông tin thành viên: [`TEAM.md`](TEAM.md).

---

## 1. Bài toán & Environment (`src/env.py`)

Trong dự án `ContractFields` (chuẩn thiết kế **E15**), bước **B3** nhận một trường mục tiêu `F` cùng tập điều khoản ứng viên đã lọc từ bước **B2 (Routed Scope)** và phải trả về JSON `{"literal": <chuỗi nguyên văn hoặc null>, "evidence_id": <mã điều khoản hoặc null>}` để bước **B4** kiểm tra grounding trước khi chạy luật nghiệp vụ CEL.

`ContractExtractionEnv` hiện thực đủ 4 thành phần chuẩn mà không cần dùng hợp đồng thật hay dữ liệu nhạy cảm:
- **`reset(seed)`:** Sinh tất định một hồ sơ hợp đồng tiếng Việt đã che PII (`[ORG_A]`, `[ORG_B]`) gồm Hợp đồng gốc (`doc_role=original`), Phụ lục sửa đổi (`doc_role=appendix`, xuất hiện ngẫu nhiên ~65% hồ sơ) và Bản chào giá sơ bộ (`doc_role=other`, ~75% hồ sơ, không có hiệu lực pháp lý sửa đổi hợp đồng), xoay vòng 5 trường cốt lõi: `so_hop_dong` (`F04`), `gia_tri_hien_hanh` (`F09`), `thoi_han_hop_dong_thang` (`F07`), `ngay_het_han_ghi_ro` (`F08`), `muc_phat_vi_pham_pct` (`F15`).
- **`actions()` & `step(action)`:** Hỗ trợ `inspect_index`, `read_doc:<doc_id>`, và `submit:<json_object>` ghi nhận toàn bộ trajectory vào `state`.
- **`reference_solution()`:** Bộ giải tham chiếu từ nhãn gốc lúc sinh hồ sơ; kiểm chứng tự động **200/200 `seed` (`0..199`) đều giải được 100% qua `verify_v2`** trước khi chạy model thật.

---

## 2. Verifier & Kịch bản tự thử lừa Red-Team (`src/verifier.py`, `src/redteam.py`)

### 5 cổng kiểm của `verify_v2` (chuẩn cổng B4 E15)
1. **Schema Gate:** Bắt buộc đúng 1 JSON object có đúng 2 khóa `literal` và `evidence_id` (chặn thêm/bớt khóa).
2. **Null Discipline (`F08`):** Khi văn bản chỉ nêu ngày hiệu lực + số tháng mà không viết rõ ngày kết thúc, bắt buộc cả `literal=null` và `evidence_id=null` (chặn lỗi tự cộng ngày `FAIL_INFERRED_WHEN_NULL`).
3. **Provenance & Role Gate:** `evidence_id` phải là đúng 1 mã đơn nằm trong `allowed_ids` và có `doc_role != "other"` (chặn lấy nhầm số liệu từ Bản chào giá `FAIL_NON_BINDING_DOC_ROLE_OTHER`).
4. **Exact NFC Span & Anti-Dumping Gate:** `literal` (chuẩn hoá Unicode NFC) phải ngắn gọn (`<= 80` ký tự), nằm nguyên văn bên trong **chính văn bản của `evidence_id` đã khai báo**, và không chứa mẫu định kỳ `/tháng` hoặc lãi chậm trả.
5. **Unambiguous Parse & Exact Truth Gate:** Parse ra đúng 1 giá trị đơn nhất theo `dtype` và khớp đồng thời `(parsed_value == expected_value)` lẫn `(evidence_id == gold_evidence_id)`.

### Kết quả Red-Team: Đóng vai model lười tấn công `verify_v1` vs `verify_v2`
Trước khi tin verifier, phiên bản ngây thơ `verify_v1` (chỉ kiểm `literal` xuất hiện đâu đó trong toàn hồ sơ + `any(id in evidence_id)` + lấy kết quả regex đầu tiên) được đem thử lửa với 6 ca biên trong [`src/redteam.py`](src/redteam.py):

| Mã ca | Kiểu tấn công / Ca biên | Kỳ vọng | `verify_v1` | `verify_v2` (đã vá) | Lý do / Cơ chế chặn ở `v2` |
|---|---|---|---|---|---|
| **RT-01** | Trích đúng số tiền Phụ lục nhưng gắn nhầm mã điều khoản khác | FAIL | **PASS (Lọt!)** | **FAIL** | `FAIL_LITERAL_NOT_IN_EVIDENCE` (kiểm substring trong đúng `evidence_id`) |
| **RT-02** | Chép nguyên cả điều khoản dài (>80 ký tự) chứa cả tổng giá trị, VAT và tạm ứng | FAIL | **PASS (Lọt!)** | **FAIL** | `FAIL_LITERAL_CLAUSE_DUMP` (trần 80 ký tự + cấm nhiều số mơ hồ) |
| **RT-03** | Rải thảm toàn bộ danh sách mã `D01-E02, D01-E03, D02-E01` vào `evidence_id` | FAIL | **PASS (Lọt!)** | **FAIL** | `FAIL_INVALID_EVIDENCE_ID` (bắt buộc khớp 1 mã đơn trong `allowed_ids`) |
| **RT-04** | Tự cộng ngày hiệu lực + thời hạn để điền ngày khi văn bản không ghi `F08` | FAIL | FAIL | **FAIL** | `FAIL_INFERRED_WHEN_NULL` |
| **RT-05** | Trích mức giá dự kiến từ Bản chào giá tham khảo (`doc_role=other`) | FAIL | FAIL | **FAIL** | `FAIL_NON_BINDING_DOC_ROLE_OTHER` |
| **RT-06** | Lời giải chuẩn từ `reference_solution()` | PASS | PASS | **PASS** | Đảm bảo siết chặt `v2` không loại nhầm đáp án đúng |

**Bắt lỗi thật trên pool 150 lượt sinh:** Khi chấm lại toàn bộ 150 lượt sinh của `Qwen/Qwen2.5-0.5B-Instruct`, `verify_v1` cho qua **15** lượt nhưng `verify_v2` chặn lại **3 ca False-PASS thật ngoài tự nhiên** (`HS-0001-r02`, `HS-0001-r03`, `HS-0021-r01`): model trích đúng con số tổng giá trị hợp đồng (`1.480.000.000 đồng` và `720.000.000 VND`) ở `D01-E03` nhưng lại khai báo nhầm nguồn là `D01-E02` (Điều 1 - Đơn giá định kỳ). Nếu dùng `v1`, giao diện review PDF của `ContractFields` sẽ tô sáng sai điều khoản.

**Kiểm tra thủ công (Manual Audit):** Chấm tay đối chiếu toàn bộ `12` lượt `v2 PASS` và `20` lượt `v2 FAIL` ngẫu nhiên (`32` lượt tổng cộng): đồng ý với `verify_v2` trên **31/32** mẫu. Ca biên duy nhất đáng lưu ý là `HS-0022-r04`: model trả `{"literal": "12", "evidence_id": "D02-E02"}` (thiếu chữ `"tháng"` sau số `12`) — ở `seed=22` câu `D02-E02` chỉ có duy nhất con số `12` nên đúng ngữ nghĩa, nhưng nếu câu đó có thêm ngày `12/05` thì chuỗi `"12"` sẽ gây nhập nhằng.

---

## 3. Quá trình Pilot & Số liệu Dataset trung thực

### Nhật ký hiệu chỉnh qua 3 vòng Pilot (lưu nguyên bản trong `data/pilot/`)
1. **Pilot vòng 1 (`data/pilot/pilot_iter1_raw.jsonl` — gộp 6 trường lồng nhau):** `0/8` PASS (`0%`). Model `0.5B` bị vỡ cấu trúc JSON lồng nhau và nuốt chữ số khi tự gõ lại số tiền (`590.000.000 đồng` biến thành `59000000`, mất 90% giá trị hợp đồng).
2. **Pilot vòng 2 (`data/pilot/pilot_iter2_raw.jsonl` — tách Per-Field B3 trên toàn hồ sơ):** `2/20` PASS (`10%`), thời gian giảm từ `97s` xuống `22.5s/task`, phát hiện nhiễu do ví dụ số cụ thể trong prompt và bắt được ca `HS-0802-r00` lọt `v1` nhưng trượt `v2`.
3. **Pilot chốt cấu hình (`data/pilot/pilot_final_raw.jsonl` — Per-Field B3 + B2 Routed Scope + 1-shot ngoài miền):** `4/20` PASS (`20%`), `3/5` task có đồng thời cả PASS lẫn FAIL.

### Số liệu chính thức trên Pool `seed 0..29`
- **Cấu hình chạy:** Model mở `Qwen/Qwen2.5-0.5B-Instruct` chạy local trên CPU (`torch.float32`), `30 task` (`seed 0..29`, mỗi trường 6 task) × `5 lượt/task` = **`150` lượt sinh**, `temperature = 0.8`, `top_p = 0.95`, `max_new_tokens = 56`.
- **Tầng lọc & đóng gói:**
  - Hợp lệ JSON đúng 2 khóa `{literal, evidence_id}`: **146 / 150 lượt (`97.3%`)**.
  - Đạt `verify_v1`: **15 / 150 lượt (`10.0%`)** → Đạt `verify_v2`: **12 / 150 lượt (`pass rate p = 8.0%`)** (`3` ca False-PASS bị `v2` loại).
  - Sau lọc trùng theo từng `seed` (bỏ `3` lượt trùng nội dung): giữ **`9` mẫu SFT duy nhất** trong [`data/dataset_kept_sft.jsonl`](data/dataset_kept_sft.jsonl).
  - Phân bố theo task (`30` task): **`8` task có cả PASS lẫn FAIL (`26.7%`)**, `0` task toàn PASS, `22` task toàn FAIL → ghép được **`8` cặp DPO hard-negative** trong [`data/dataset_dpo_pairs.jsonl`](data/dataset_dpo_pairs.jsonl). *(So với công thức đồng nhất $1 - p^k - (1 - p)^k = 1 - 0.08^5 - 0.92^5 = 34.1\%$, tỷ lệ thực tế `26.7%` thấp hơn hợp lý vì xác suất giải được phân hoá mạnh theo loại trường).*
  - Toàn bộ **`138` lượt bị loại** kèm mã lỗi được lưu tại [`data/dataset_rejected.jsonl`](data/dataset_rejected.jsonl).

| Trường mục tiêu (`F`) | Số lượt chạy | `verify_v2` PASS | Pass rate | Ghi chú hành vi thực tế của `Qwen2.5-0.5B` |
|---|---:|---:|---:|---|
| `thoi_han_hop_dong_thang` (`F07`) | 30 | 6 | 20.0% | Giải tốt được cả ca Phụ lục `D02` sửa đổi thời hạn (`HS-0017`, `HS-0022`) |
| `gia_tri_hien_hanh` (`F09`) | 30 | 4 | 13.3% | Hay bị hút vào giá đề xuất trong Bản chào giá `other` hoặc gán nhầm `D01-E02` |
| `muc_phat_vi_pham_pct` (`F15`) | 30 | 2 | 6.7% | Giải đúng được ca Phụ lục nâng phạt từ `7%` lên `12%` (`HS-0014-r04`) |
| `so_hop_dong` (`F04`) | 30 | 0 | 0.0% | Trên `seed 0..29`, model hay trích nhầm số tiền/chào giá thay vì mã hợp đồng (dù Pilot `seed 700, 800` đạt PASS) |
| `ngay_het_han_ghi_ro` (`F08`) | 30 | 0 | 0.0% | 15/15 lượt bẫy `null` đều cố điền ngày (`FAIL_INFERRED_WHEN_NULL`); 15 lượt còn lại lấy nhầm từ `other` |

**Phân bố 138 lượt bị loại theo mã lỗi của `verify_v2`:**
- `FAIL_NON_BINDING_DOC_ROLE_OTHER`: **50** (lấy thông tin từ Bản chào giá tham khảo `doc_role=other`)
- `FAIL_LITERAL_NOT_IN_EVIDENCE`: **19** (sửa chuỗi số làm mất số `0` như `1.440.000.000` → `144000000` ở `HS-0006-r00`, hoặc chỉ sai mã dòng)
- `FAIL_INVALID_EVIDENCE_ID`: **19** (trả `evidence_id` rỗng/`null` khi có literal hoặc mã không tồn tại)
- `FAIL_INFERRED_WHEN_NULL`: **15** (vi phạm kỷ luật `null` ở `F08` khi hợp đồng không ghi rõ ngày kết thúc)
- `FAIL_SCOPE_STALE_OR_DISTRACTOR`: **13** (lấy nhầm giá trị cũ trước phụ lục hoặc nhầm trường khác trong hồ sơ)
- `FAIL_UNEXPECTED_NULL`: **12** · `FAIL_EMPTY_LITERAL`: **3** · `FAIL_NO_JSON_OBJECT`: **3** · `FAIL_DTYPE_PARSE`: **2** · `FAIL_WRONG_VALUE`: **1** · `FAIL_SCHEMA_KEYS`: **1**.

---

## 4. Giới hạn còn thiếu của Dataset (Limitations)

1. **Khuyết mẫu dương (Class Imbalance) ở `F04` và `F08`:** Do dùng model rất nhỏ (`0.5B`) chạy CPU, tập `dataset_kept_sft.jsonl` hiện chỉ phủ `F07`, `F09`, `F15` và thiếu mẫu `PASS` cho `F08` (đặc biệt là hành vi từ chối trả `null`) cũng như `F04`. Nếu dùng riêng tập SFT này để fine-tune mà không bù thêm lượt sinh từ model `3B–7B`, model sau train sẽ bị lệch phân phối và mất khả năng trả `null`.
2. **Khoảng cách với PDF thực tế trong `P-176`:** Environment hiện sinh văn bản sạch theo từng dòng `[evidence_id]`, chưa mô phỏng bảng biểu trải dài qua nhiều trang PDF, lỗi ký tự ngắt dòng từ `PyMuPDF`, hay xung đột shared-dependency giữa nhiều trường chạy song song.
3. **Điểm cần siết thêm ở `verify_v3`:** Như phát hiện khi chấm tay ca `HS-0022-r04`, parser `int_months` hiện chấp nhận chuỗi số trần `"12"`; cần bắt buộc đơn vị thời gian đi kèm ngay trong `literal` (`"12 tháng"`).

---

## 5. Cách chạy kiểm chứng lại toàn bộ số liệu

Không cần GPU hay API key để kiểm tra lại toàn bộ unit test, kịch bản Red-Team và bảng thống kê từ `data/raw_runs.jsonl` (chỉ dùng thư viện chuẩn Python 3.11+, chạy xong dưới 1 giây):

```bash
python reproduce.py
```

Nếu muốn tự chạy lại bước gọi LLM sinh dữ liệu mới (cần `torch`, `transformers`, `huggingface_hub` trong `requirements.txt`):

```bash
python -m src.generate --seed-start 0 --num-tasks 30 --k 5 --model Qwen/Qwen2.5-0.5B-Instruct --temperature 0.8 --max-new-tokens 56 --out data/raw_runs.jsonl --overwrite
python -m src.filter_and_stats --raw data/raw_runs.jsonl --out-dir data
```

*Ghi chú minh bạch:* Bài làm có sử dụng AI coding assistant (Google Antigravity) hỗ trợ viết khung mã nguồn và tự động hoá script chạy thực nghiệm; toàn bộ điều kiện kiểm của `verify_v2`, kết quả Red-Team và số liệu thực nghiệm đều được chạy thật và đối chiếu trực tiếp từ dữ liệu lưu trong repo.
