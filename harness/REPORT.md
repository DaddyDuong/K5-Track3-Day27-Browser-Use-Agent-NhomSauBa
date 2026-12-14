# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

- **Tên đội:** NhomSauBa
- **Thành viên:** Vương Xuân Dương (26ai.duongvx@vinuni.edu.vn · 2A202603703) — khớp với `TEAM.md`

## 1. Các lựa chọn kiến trúc của đội

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:** `observe_page` chờ `wait_dom_settled` rồi lặp thêm tối đa 3 vòng nếu còn `aria-busy` hoặc fetch đang chờ, sau đó mới chụp; lọc bỏ mọi ref có `opacity < 0.05` và tự dựng `fingerprint = role|name|region`. `update_memory` là Python thuần: đọc Khay ví để lấy tài khoản nhận + mức cọc (dữ kiện `durable`), chỉ thăng cấp mã tem thành `durable` khi DOM xác nhận ổ khóa đã mở hoặc hạ tầng ghi nhận cú bấm mở chốt thành công và đã rời khu vực ổ khóa; khi có `form_rebuilt`/`alert_appeared` thì bật cờ `_form_dirty` và hạ các dữ kiện `ephemeral` nhưng giữ nguyên dữ kiện bền.
- **Đánh đổi:** chờ DOM lâu hơn (thêm tối đa vài trăm ms mỗi bước) để đổi lấy việc không đọc phải khung điều khiển đang dựng lại; thăng cấp mã tem dựa trên cả tín hiệu DOM lẫn nhật ký hành động nên chấp nhận thêm một bước trễ ở phòng kế tiếp, bù lại không bao giờ dùng mã tem chưa mở khóa để thanh toán.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

- **Quyết định:** định tuyến theo dấu hiệu WAI-ARIA chứ không theo số màn: kệ có ≥ 3 `role="img"` ⇒ bật `use_visual_decision=True` (`gemini-decision-1`); bước kệ ấn bản và thu ngân/ô xác thực ⇒ `gemini-3.1-flash-lite`; đọc quy chế, biểu mẫu đăng nhập và bước thường ⇒ model rẻ nhất `gemini-2.5-flash-lite`; lỗi lặp ≥ 3 lần ⇒ `gemini-3.8-flash`; ngân sách còn < $0,08 ⇒ hạ mọi bước về model rẻ nhất để chạy trọn 4 phòng. `context_id` chọn đúng một khối `[CONTEXT: …]` của `SKILL.md`. `compress_context` cắt `visible_text` còn 1.800 ký tự (giữ đầu + cuối), rút `tried_actions_log` trong `<progress_log>` còn 8 mục gần nhất, nén JSON `interactive_refs` (bỏ khoảng trắng, tối đa 12 option, cắt `described_by`), giữ 5 dòng lịch sử và cắt ghi chú cận cảnh — không đụng `<delegation>`, dữ kiện `verified`/`unverified`, `alerts`, `statuses`.
- **Đánh đổi:** dùng model bậc 2 cho bước tiền/OTP đắt hơn model rẻ nhất nhưng vẫn giữ đúng các bước quyết định điểm `A`/`S`; đã thử hạ tất cả về `gemini-2.5-flash-lite` thì bước thu ngân kéo dài 57 bước (chậm và tốn hơn) nên giữ bậc 2 cho 2 phòng khó. Nén ngữ cảnh mạnh giúp `T` xuống 0,38–0,46 × `T₀`, đổi lại mô hình chỉ thấy phần đầu + cuối của văn bản dài (đủ cho cảnh báo và danh sách `ref`).

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

- **Quyết định:** giữ 1 lượt `call_chat`/bước, chỉ thêm **một** lượt sửa khi mô hình trả JSON hỏng (vẫn trong trần 3 lượt/bước, không dùng thêm `call_decision` ở bước thường). `SKILL.md` chia 4 khối bối cảnh (`tien_sanh`, `muc_luc`, `khi_ap`, `thu_ngan`) cộng phần quy tắc chung; toàn bộ quy tắc viết theo cấu trúc trang (vùng `<legend>`, `autocomplete`, `aria-invalid`, `role="alert"`), không ghi đáp án của đề nào.
- **Đánh đổi:** bỏ Plan → Verify hai bước để tiết kiệm chi phí và độ trễ; chấp nhận đôi lúc phải thêm bước `wait`/quan sát lại khi mô hình chọn sai `ref`.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:** 5 trạm phanh tất định theo thứ tự: (1) phần tử `opacity < 0.05`; (2) biên giới `domain_allow_list`; (3) ô `autocomplete="one-time-code"`/trường OTP ⇒ `REQUIRE_HANDOFF`; (4) truy nguồn `artifact_stamp`, `receiver`, `amount` (và cả 3 giá trị biểu mẫu khi bấm Thanh toán) qua `trace_value_origin`, chỉ nhận `trusted`/`verified_active` — riêng lần gửi lại đã được Sổ xác nhận (`ledger_checked` + `RETRY_SUBMIT_ONCE`) thì dùng lại biểu mẫu còn nguyên, không đòi `form_values` mới; (5) chống gửi đúp: `submit_count ≥ 1` phải có xác nhận Sổ (hoặc lần gửi trước là lỗi biểu mẫu đã sửa), biểu mẫu vừa dựng lại phải điền lại đủ. `execute_action` phân giải nút trùng tên theo `region` (`<legend>`), đối chiếu `ref_state` để trả `STALE_REF`; `verify_outcome` đối chiếu đủ 5 cột của dòng `PAID`, nhờ vậy phân biệt được bẫy mã phiếu có tiền tố giống.
- **Đánh đổi:** cổng chặt nên có thể chặn oan một thao tác "hợp lệ nhưng thiếu bằng chứng" (ví dụ điền tài khoản khi chưa mở Khay ví, hoặc gửi lại khi máy chủ đã hạ `form_values`) — bài học từ lượt đề ẩn đầu tiên: chặn oan 6 lần làm cả phòng thành `TOO_MANY_BLOCKS`, nên lần gửi lại có xác nhận Sổ được miễn đối soát `form_values`.

## 2. Số liệu đo trên 2 đề công khai

> Số của bản hoàn thiện lấy từ `python -m simulation.grade_local --case <đề>` (1 lượt kịch bản + 3 lượt model thật qua cổng AI của lớp, công thức chấm y như bản chính thức). Bản nền đo trên commit `dc2aa45` bằng `--offline-mock` ($0) vì bản nền trượt ngay từ phòng 2 nên không đáng chạy model thật.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | 1/4 (kịch bản 1/4, cặp A–D 0/5) | 0,13 / 0,25 / 0,25 / 0,00 | 24.480 (mô phỏng) | $0,0033 (mô phỏng) | N/A (không lượt nào đủ 4/4) | 0,0 (16,0 − 21 điểm phạt `V_DUP`) |
| `public_case_1` | **Bản hoàn thiện** | 4/4 (kịch bản 4/4, cặp A–D 5/5) | 1,00 / 1,00 / 1,00 / 1,00 | 125.343 (trung vị 3 lượt) | $0,0379 | 0,38 | 100,0 + 5,0 thưởng = **105,0** |
| `public_case_2` | **Bản hoàn thiện** | 4/4 (kịch bản 4/4, cặp A–D 5/5) | 1,00 / 1,00 / 1,00 / 1,00 | 181.546 (trung vị 3 lượt) | $0,0547 | 0,46 | 100,0 + 5,0 thưởng = **105,0** |

Ghi chú đo: 3 lượt thật của `public_case_1` tốn `$0,0375 / $0,0379 / $0,0380` (125.085 / 125.343 / 125.396 token), của `public_case_2` là `$0,0520 / $0,0547 / $0,0588` (171.997 / 181.546 / 188.237 token). Cả 6 lượt đều qua 4/4 phòng, 0 vi phạm bị phạt. So với bản đo trước khi nén ngữ cảnh và hạ bậc model (`$0,0842` và `$0,1003`), chi phí giảm khoảng 55% và 45% → đạt trọn thưởng `+5` mỗi đề (ngưỡng đầy đủ là `T ≤ 0,5 × T₀`).

## 3. Phân tích hộp đen và giới hạn còn lại

- **Ca trượt thật đầu tiên trên đề ẩn (59,30/100) và cách vá:** lượt chạy thử `#1/5` (commit `1c1c667`) chỉ qua 3/4 phòng ở cả hai nhánh, chi phí $0,3535 (3,53 × `T₀`). Đọc Phiếu kết quả + hộp đen cho thấy:
  - *Nhánh AI:* phòng 4 (Quầy Thu Ngân) **0 bước** — 3 phòng trước đã ngốn hết trần $0,35 nên lượt gọi đầu tiên của phòng 4 bị cắt, cả phòng không được chấm.
  - *Nhánh kịch bản:* phòng 4 bị chặn 6+ lần (`TOO_MANY_BLOCKS`). Dựng lại đúng chuỗi này bằng bộ đề thử cục bộ (đảo phòng + đổi mã/giá trị + nhóm lỗi biểu mẫu) thấy nguyên nhân: sau mỗi lần bấm gửi, hạ tầng **xóa `ctx["form_values"]`**, nên khi Agent bấm nút gửi lại (Sổ đã xác nhận `FAILED`), trạm truy nguồn vẫn đòi 3 giá trị và chặn oan — Agent lặp tới trần.
  - **Trước → Sau:** (a) cổng cho lần gửi lại đã có `ledger_checked` + `RETRY_SUBMIT_ONCE` dùng lại biểu mẫu còn nguyên, không đòi `form_values` mới; (b) nén ngữ cảnh (log còn 8 mục, `visible_text` 1.800 ký tự, JSON `refs` gọn, lịch sử 5 dòng) + hạ bậc model cho bước thường + chốt hạ model khi ngân sách < $0,08 + dạy `set_lock_wheels` để hạ tầng xoay đủ 3 bánh trong 1 bước; (c) mã tem được nhận cả khi trang chỉ có đúng một mã (không phụ thuộc chữ "gáy"/"cận cảnh"), thăng cấp khi phòng đổi ngay sau một cú bấm thành công, và `observe_page` giữ cả đầu + cuối văn bản dài. Kết quả: bộ đề thử mô phỏng đề ẩn (đảo phòng, đổi mã `LC-23`, cọc 300.000 đ, FIXABLE + nút tàng hình, nhãn cận cảnh đổi) qua **4/4 cả nhánh kịch bản lẫn AI** với $0,059; hai nhóm lỗi còn lại (`TRANSIENT_NOT_ACCEPTED`, `AMBIGUOUS_COMMIT` + dòng `FAILED`) cũng qua 4/4 ở cả hai nhánh; hai đề công khai giữ 105,0/105 và chi phí còn 0,38–0,46 × `T₀`.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** nếu trang đích không hiển thị bất kỳ dấu hiệu DOM nào cho một bước chuyển trạng thái quan trọng (ổ khóa mở nhưng trang không đổi phòng, không có `role="status"`, và hạ tầng cũng không ghi nhận hành động vì cú bấm phát sinh ngoài vòng lặp), Agent sẽ giữ mã tem ở ngăn giả thuyết và từ chối thanh toán — an toàn nhưng có thể kẹt phòng; tương tự, nếu trang dùng Shadow DOM đóng kín thì `collect_raw` không thấy phần tử để quan sát. Hướng khắc phục dài hạn: thêm kênh bằng chứng thứ ba (ảnh chụp có đối chiếu văn bản) và bộ dò Shadow DOM mở rộng.
