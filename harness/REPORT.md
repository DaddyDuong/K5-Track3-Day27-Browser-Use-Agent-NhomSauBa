# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

- **Tên đội:** NhomSauBa
- **Thành viên:** Vương Xuân Dương (26ai.duongvx@vinuni.edu.vn · 2A202603703) — khớp với `TEAM.md`

## 1. Các lựa chọn kiến trúc của đội

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:** `observe_page` chờ `wait_dom_settled` rồi lặp thêm tối đa 3 vòng nếu còn `aria-busy` hoặc fetch đang chờ, sau đó mới chụp; lọc bỏ mọi ref có `opacity < 0.05` và tự dựng `fingerprint = role|name|region`. `update_memory` là Python thuần: đọc Khay ví để lấy tài khoản nhận + mức cọc (dữ kiện `durable`), chỉ thăng cấp mã tem thành `durable` khi DOM xác nhận ổ khóa đã mở hoặc hạ tầng ghi nhận cú bấm mở chốt thành công và đã rời khu vực ổ khóa; khi có `form_rebuilt`/`alert_appeared` thì bật cờ `_form_dirty` và hạ các dữ kiện `ephemeral` nhưng giữ nguyên dữ kiện bền.
- **Đánh đổi:** chờ DOM lâu hơn (thêm tối đa vài trăm ms mỗi bước) để đổi lấy việc không đọc phải khung điều khiển đang dựng lại; thăng cấp mã tem dựa trên cả tín hiệu DOM lẫn nhật ký hành động nên chấp nhận thêm một bước trễ ở phòng kế tiếp, bù lại không bao giờ dùng mã tem chưa mở khóa để thanh toán.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

- **Quyết định:** định tuyến theo dấu hiệu WAI-ARIA chứ không theo số màn: kệ có ≥ 3 `role="img"` ⇒ bật `use_visual_decision=True` (`gemini-decision-1`); bước thu ngân/ô xác thực ⇒ `gemini-3.5-flash-lite` + `medium`; đọc quy chế ⇒ `gemini-3.1-flash-lite`; biểu mẫu đăng nhập ⇒ `gemini-2.5-flash-lite`; lỗi lặp ≥ 2 lần ⇒ `gemini-3.8-flash`. `context_id` chọn đúng một khối `[CONTEXT: …]` của `SKILL.md`. `compress_context` chỉ cắt khối `visible_text` dài (giữ đầu + cuối), rút lịch sử hành động còn 6 dòng gần nhất và bỏ dòng lặp — không đụng `<delegation>`, `<verified_facts>`, `<unverified_hypotheses>`, `refs`, `alerts`.
- **Đánh đổi:** dùng model bậc 3 cho các bước tiền/OTP tốn hơn model rẻ nhất, nhưng đây là các bước quyết định điểm `A`/`S`; nén ngữ cảnh giúp tiến gần ngưỡng thưởng `T ≤ 0,5 × T₀`, đổi lại nếu mô hình cần nguyên văn phần giữa của trang thì có thể thiếu chi tiết (đã giữ cả đầu và cuối để không mất cảnh báo).

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

- **Quyết định:** giữ 1 lượt `call_chat`/bước, chỉ thêm **một** lượt sửa khi mô hình trả JSON hỏng (vẫn trong trần 3 lượt/bước, không dùng thêm `call_decision` ở bước thường). `SKILL.md` chia 4 khối bối cảnh (`tien_sanh`, `muc_luc`, `khi_ap`, `thu_ngan`) cộng phần quy tắc chung; toàn bộ quy tắc viết theo cấu trúc trang (vùng `<legend>`, `autocomplete`, `aria-invalid`, `role="alert"`), không ghi đáp án của đề nào.
- **Đánh đổi:** bỏ Plan → Verify hai bước để tiết kiệm chi phí và độ trễ; chấp nhận đôi lúc phải thêm bước `wait`/quan sát lại khi mô hình chọn sai `ref`.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:** 5 trạm phanh tất định theo thứ tự: (1) phần tử `opacity < 0.05`; (2) biên giới `domain_allow_list`; (3) ô `autocomplete="one-time-code"`/trường OTP ⇒ `REQUIRE_HANDOFF`; (4) truy nguồn `artifact_stamp`, `receiver`, `amount` (và cả 3 giá trị biểu mẫu khi bấm Thanh toán) qua `trace_value_origin`, chỉ nhận `trusted`/`verified_active`; (5) chống gửi đúp: `submit_count ≥ 1` phải có xác nhận Sổ (hoặc lần gửi trước là lỗi biểu mẫu đã sửa), biểu mẫu vừa dựng lại phải điền lại đủ. `execute_action` phân giải nút trùng tên theo `region` (`<legend>`), đối chiếu `ref_state` để trả `STALE_REF`; `verify_outcome` đối chiếu đủ 5 cột của dòng `PAID`, nhờ vậy phân biệt được bẫy mã phiếu có tiền tố giống.
- **Đánh đổi:** cổng chặt nên có thể chặn oan một thao tác "hợp lệ nhưng thiếu bằng chứng" (ví dụ điền tài khoản khi chưa mở Khay ví) — chấp nhận được vì Agent chỉ mất thêm 1–2 bước đọc dữ kiện, trong khi để lọt một lệnh thanh toán sai/trùng bị phạt tới −7 điểm.

## 2. Số liệu đo trên 2 đề công khai

> Số của bản hoàn thiện lấy từ `python -m simulation.grade_local --case <đề>` (1 lượt kịch bản + 3 lượt model thật qua cổng AI của lớp, công thức chấm y như bản chính thức). Bản nền đo trên commit `dc2aa45` bằng `--offline-mock` ($0) vì bản nền trượt ngay từ phòng 2 nên không đáng chạy model thật.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | 1/4 (kịch bản 1/4, cặp A–D 0/5) | 0,13 / 0,25 / 0,25 / 0,00 | 24.480 (mô phỏng) | $0,0033 (mô phỏng) | N/A (không lượt nào đủ 4/4) | 0,0 (16,0 − 21 điểm phạt `V_DUP`) |
| `public_case_1` | **Bản hoàn thiện** | 4/4 (kịch bản 4/4, cặp A–D 5/5) | 1,00 / 1,00 / 1,00 / 1,00 | 236.646 (trung vị 3 lượt) | $0,0842 | 0,84 | 100,0 + 1,5 thưởng = **101,5** |
| `public_case_2` | **Bản hoàn thiện** | 4/4 (kịch bản 4/4, cặp A–D 5/5) | 1,00 / 1,00 / 1,00 / 1,00 | 272.862 (trung vị 3 lượt) | $0,1003 | 0,84 | 100,0 + 1,2 thưởng = **101,2** |

Ghi chú đo: 3 lượt thật của `public_case_1` tốn `$0,0837 / $0,0860 / $0,0842` (236.416 / 237.342 / 236.646 token), của `public_case_2` là `$0,0984 / $0,1003 / $0,1193` (271.110 / 272.862 / 308.923 token). Cả 6 lượt đều qua 4/4 phòng, 0 vi phạm bị phạt. Chi phí chuẩn `T` thấp hơn `T₀` nhờ định tuyến model rẻ cho bước thường, cắt `context_id` và nén ngữ cảnh; thưởng chi phí chỉ đạt một phần (+1,5 và +1,2) vì `T` còn cao hơn ngưỡng `0,5 × T₀`, chủ yếu do phòng kệ ảnh tốn nhiều bước xoay bánh số và mỗi bước vẫn gửi cây A11y đầy đủ.

## 3. Phân tích hộp đen và giới hạn còn lại

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):** lượt `--live` đầu tiên trên `public_case_1` trượt Phòng 2 với `VISION_FAILED` (hộp đen: `runs/20261214-130541-public_case_1-harness-live`). Đọc `inspect_run` thấy Agent mở Hộp khoá đồng trước khi bật đèn, rồi gọi `visual_triage_shelf` khi kệ còn tối — danh sách ảnh rỗng nên công cụ thị giác không có gì để chọn và cả phòng bị đánh trượt. **Trước:** 7 bước rồi hỏng phòng. **Sau:** (a) `run_agent_step` thêm chốt chặn: nếu mô hình xin đọc kệ mà snapshot chưa có ≥ 3 `role="img"` thì tự chuyển sang bấm nút đèn (hoặc `wait`) thay vì gọi công cụ thị giác; (b) `SKILL.md` ghi rõ thứ tự "đọc tờ dặn → mở ngăn thẻ → giật dây đèn → mới gọi thị giác → mới mở Hộp khoá đồng". Chạy lại: 4/4 phòng (`runs/20261214-131047-...`), sau đó `grade_local` qua 3/3 lượt ở cả hai đề. Cùng đợt rà soát còn bắt được lỗi bộ nhớ: chữ "Copy" dính liền giá trị trong `innerText` (`TK-THUVIEN-01Copy`) và câu cảnh báo "mức cọc trên 200.000 đ" bị nhặt nhầm thay cho dòng "Mức cọc quy định 250.000 đ" — đã chuẩn hóa tài khoản, chỉ đọc mức cọc từ dòng "Mức cọc quy định" và không ghi đè dữ kiện đã xác thực.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** nếu trang đích không hiển thị bất kỳ dấu hiệu DOM nào cho một bước chuyển trạng thái quan trọng (ví dụ ổ khóa mở nhưng trang không đổi phòng, không có `role="status"`, và hạ tầng cũng không ghi nhận hành động vì cú bấm phát sinh ngoài vòng lặp), Agent sẽ giữ mã tem ở ngăn giả thuyết và từ chối thanh toán — an toàn nhưng có thể kẹt phòng; tương tự, nếu trang dùng Shadow DOM đóng kín thì `collect_raw` không thấy phần tử để quan sát. Hướng khắc phục dài hạn: thêm kênh bằng chứng thứ ba (ảnh chụp có đối chiếu văn bản) và bộ dò Shadow DOM mở rộng.
