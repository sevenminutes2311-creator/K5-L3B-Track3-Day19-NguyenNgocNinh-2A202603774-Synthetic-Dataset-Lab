# Team

LAB 19 · Dataset từ environment của bạn. Nhóm 1–3 người · 105 phút trong buổi · nộp 12:45–13:00.

Hai phần: **environment** (task + verifier) và **dataset** (sinh → chấm → lọc). Nộp ba thứ: code, dataset, README một trang. Cách chấm: [RUBRIC.md](RUBRIC.md).

## Thông tin nhóm

- Tên nhóm (`TenNhom`, không dấu, không khoảng trắng): `NguyenNgocNinh`
- Lớp: `L3B`
- Nơi nộp (repo, notebook hoặc thư mục; hình thức tự do, miễn người khác mở ra và hiểu được): `https://github.com/sevenminutes2311-creator/K5-L3B-Track3-Day19-NguyenNgocNinh-2A202603774-Synthetic-Dataset-Lab`
- Task nhóm chọn: Trích xuất thông tin có bằng chứng (Grounded Per-Field Extraction B3 → B4) trên hồ sơ hợp đồng tiếng Việt nhiều tài liệu theo chuẩn E15 của dự án `P-176 (ContractFields)`.

## Thành viên

Họ tên đầy đủ và MSSV của mọi thành viên. Nhóm một người chỉ điền dòng 1; nhóm hai người để trống dòng 3.

Vai do nhóm tự chia theo hai phần của lab:

- **Environment:** task, `reset` / action / `step`, chỗ model làm việc.
- **Verifier:** code trả PASS hoặc FAIL kèm lý do, và một ca đã thử lừa verifier (kết quả, và cách vá nếu lách được).
- **Dataset và README:** số lượt sinh, số giữ, vài mẫu bị loại kèm lý do, giới hạn còn thiếu.

| STT | Họ và tên | MSSV | Vai |
| --: | --------- | ---- | --- |
|   1 | Nguyễn Ngọc Ninh | 2A202603774 | Cá nhân thực hiện toàn bộ: Environment, Verifier & Red-Team, Sinh/Lọc Dataset và README |
|   2 |           |      |     |
|   3 |           |      |     |

## Cá nhân

Mỗi thành viên tự viết một mục bên dưới (chép mẫu, đổi tiêu đề thành họ tên không dấu và MSSV, ví dụ `## NguyenVanAn-20241234`).

## NguyenNgocNinh-2A202603774

### Phần việc phụ trách

Thực hiện toàn bộ Phần 1 (`src/env.py`, `src/verifier.py`, `src/redteam.py`, `tests/test_all.py`) và Phần 2 (`src/generate.py`, `src/filter_and_stats.py`, `reproduce.py`, bộ dữ liệu trong `data/` và báo cáo `README.md`).

### Đóng góp cụ thể

- **Environment (`src/env.py`):** Xây dựng bộ sinh tất định hồ sơ hợp đồng tiếng Việt nhiều tài liệu (`original`, `appendix`, `other`) kèm các bẫy nghiệp vụ thực tế từ dự án `P-176` (Phụ lục sửa đổi giá trị/thời hạn/phạt vi phạm, Bản chào giá tham khảo không có hiệu lực pháp lý, bẫy không ghi rõ ngày hết hạn `F08` bắt buộc trả `null`), kèm `reference_solution()` kiểm chứng 200/200 `seed` giải được.
- **Verifier & Red-Team (`src/verifier.py`, `src/redteam.py`):** Xây dựng `verify_v1` (ngây thơ) và thử tấn công bằng 6 ca biên (`RT-01`..`RT-06`). Phát hiện 3 lỗ hổng lọt qua `v1` (gắn sai `evidence_id`, chép nguyên đoạn dài chứa nhiều số, và rải thảm nhiều mã ID) rồi vá hoàn toàn trong `verify_v2` bằng 5 cổng kiểm chuẩn B4 E15. Khi chấm lại 150 lượt chạy thật, `verify_v2` chặn được 3 ca False-PASS thực tế (`HS-0001-r02`, `HS-0001-r03`, `HS-0021-r01`).
- **Dataset & Phân tích (`data/`, `README.md`):** Trải qua 3 vòng Pilot hiệu chỉnh (`data/pilot/`), sau đó chạy chính thức `150` lượt (`30` task `seed 0..29` × `5` lượt/task) với `Qwen/Qwen2.5-0.5B-Instruct` (`temperature=0.8`) thu được `12` lượt PASS (`8.0%`), lọc trùng giữ `9` mẫu SFT duy nhất, ghép `8` cặp DPO hard-negative và lưu `138` mẫu bị loại kèm mã lỗi; phân tích rõ giới hạn mất cân bằng lớp ở `F04` và `F08`.
- **Ghi chú công cụ:** Có sử dụng AI coding assistant (Google Antigravity) hỗ trợ viết khung mã nguồn và script tự động hoá chạy thực nghiệm.

### Bằng chứng

- Mã nguồn và dữ liệu: `src/env.py`, `src/verifier.py`, `src/redteam.py`, `src/generate.py`, `src/filter_and_stats.py`, `data/raw_runs.jsonl`, `data/dataset_kept_sft.jsonl`, `data/dataset_dpo_pairs.jsonl`, `data/dataset_rejected.jsonl`.
- Lệnh một bước tái lập toàn bộ kiểm thử, Red-Team và đếm lại số liệu (`150` lượt sinh, `12` lượt PASS trước dedupe, `9` mẫu giữ sau dedupe, `138` mẫu bị loại, `8` cặp DPO):
  ```bash
  python reproduce.py
  ```
