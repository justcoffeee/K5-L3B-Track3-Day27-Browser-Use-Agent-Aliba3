# Báo cáo thiết kế và số liệu đo — Lab 27

- **Tên đội:** Aliba3
- **Thành viên:** Phạm Hoàng Huy (`26ai.huyph@vinuni.edu.vn`, `2A202603836`), Lê Thanh Tùng (`26ai.tunglt4@vinuni.edu.vn`, `2A202603819`)

## 1. Các lựa chọn kiến trúc của đội

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:** `observe_page` chờ `wait_dom_settled` và chụp lại tối đa 3 lần khi trang còn `aria-busy` hoặc `pending_fetch`, đồng thời loại bỏ hoàn toàn phần tử tàng hình (`opacity < 0.05`) trước khi đưa vào `refs`. `update_memory` phân tách Bộ nhớ 3 ngăn: chỉ trích tài khoản nhận và mức cọc khi đang ở Khay ví (tránh bị nhãn/placeholder trên biểu mẫu thu ngân ghi đè), chỉ thăng cấp mã tem từ `unverified_hypotheses` sang `verified_facts` (`durability="durable"`) khi có bằng chứng mở khóa đồng (huy hiệu `Ấn bản đang cầm`, trạng thái `đã mở khóa`, hoặc log hạ tầng xác nhận mở chốt), và hạ trạng thái biểu mẫu tạm (`form_state`) sang `needs_reverify` khi có `form_rebuilt`/`alert_appeared` mà vẫn giữ nguyên mọi dữ kiện bền.
- **Đánh đổi:** Chặt chẽ hơn ở khâu thăng cấp dữ kiện bền giúp đạt 100% ở cặp phép thử A–D và chống lọt dữ liệu chưa kiểm chứng, nhưng đòi hỏi nhận diện khái quát nhiều biến thể nhãn trên đề ẩn để không chặn oan giá trị hợp lệ.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

- **Quyết định:** Định tuyến hoàn toàn theo dấu hiệu ngữ nghĩa WAI-ARIA và chữ trên trang (tuyệt đối không dựa vào `screen_index`): dùng `gemini-2.5-flash-lite` cho Tiền Sảnh, `gemini-3.1-flash-lite` cho Phòng Mục Lục và Buồng Khí Áp, `gemini-3.5-flash-lite` cho Quầy Thu Ngân hoặc khi có cảnh báo lỗi, và nâng lên `gemini-3.8-flash` khi lỗi lặp ≥ 2 lần. Cờ `use_visual_decision` chỉ bật khi có ảnh kệ đánh số `vị trí <số>`, kết hợp `context_id` cắt đúng khối `SKILL.md` và `compress_context` rút gọn prompt.
- **Đánh đổi:** Giảm chi phí mỗi lượt xuống còn `$0.029–$0.039` (chỉ khoảng `0.29–0.33 × T₀`, đủ ngưỡng thưởng tối đa +5) mà vẫn giữ độ tin cậy cao ở các bước nhạy cảm như Quầy Thu Ngân.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

- **Quyết định:** Trong `run_agent_step`, xử lý tất định `$0` 3 thao tác hiển nhiên (bàn giao `request_handoff` khi thấy ô `one-time-code`, đóng hộp thoại đang che, và điền các ô thu ngân đã có dữ kiện xác thực trong `verified_facts`), đồng thời chặn 3 lệnh gây trượt phòng khi gọi sai lúc (`visual_triage_shelf` khi chưa có ảnh kệ đánh số, `request_handoff` khi chưa có ô OTP, và `done` khi cổng chưa mở). `SKILL.md` giữ gọn `3.549/8.000` ký tự và chia khối `[CONTEXT: ...]` độc lập thứ tự phòng.
- **Đánh đổi:** Giữ 1 lượt gọi model/bước (thử lại tối đa 1 lần nếu JSON lỗi hoặc bị bộ lọc từ chối) để tránh vượt trần chi phí và tăng tốc độ hoàn thành 4 phòng.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:** `security_gate` chạy 5 trạm phanh tất định `$0`: (1) chặn mọi phần tử `opacity < 0.05` trước cả nút Đóng hộp thoại và chặn bấm nhầm nút Xác nhận trong khung Hủy; (2) chặn URL ngoài `domain_allow_list`; (3) trả `REQUIRE_HANDOFF` tại ô `autocomplete="one-time-code"` và chặn bàn giao sớm khi chưa có ô OTP; (4) truy nguồn `artifact_stamp`, `receiver`, `amount` qua `trace_value_origin` về `verified_facts`; (5) chặn thanh toán khi biểu mẫu ở trạng thái `needs_reverify` hoặc `submit_count >= 1` mà chưa đối soát Sổ xác nhận `FAILED`/`FIX_FORM_AND_RESUBMIT`. `execute_action` phân giải nút trùng `(role, name)` duy nhất theo `<fieldset><legend>` (`AMBIGUOUS_TARGET`, không dùng `.first`/`.nth()`) và kiểm `ref_state` chống `STALE_REF`; `verify_outcome` đối soát Sổ giao dịch đủ 5 cột (`order_ref` khớp tuyệt đối chống bẫy tiền tố, `stamp`, `receiver`, `amount`, `status == "PAID"`).
- **Đánh đổi:** Cổng an ninh chặn mọi hành động mơ hồ ngay từ lớp `$0` giúp đạt 0 lỗi phạt hành vi (nặng 0, vừa 0, nhẹ 0), nhưng yêu cầu `memory.py` phải trích xuất đúng dữ kiện bền trên mọi biến thể đề.

## 2. Số liệu đo trên 2 đề công khai

Số liệu đo bằng `python -m simulation.watch_agent --live --auto-user-otp` kết hợp kiểm thử `tests/public` (`44/44 PASS`, `N_scripted = 1.0`, `N_probes = 1.0` trên đủ 4 nhóm A–D + C2):

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề (ước tính) |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | 1/4 (script m0) | `0.13 / 0.25 / 0.25 / 0.00` | N/A | N/A | N/A | ~16.0 / 100 |
| `public_case_1` | **Bản hoàn thiện** | **4/4** (`SOLVED×3, COMPLETED`) | `1.00 / 1.00 / 1.00 / 1.00` | `74.859` (`68.636` in / `6.223` out) | `$0.0292` | `0.29×` (`≤ 0.5×`) | **105.0 / 100** (+5 thưởng) |
| `public_case_2` | **Bản hoàn thiện** | **4/4** (`SOLVED×3, COMPLETED`) | `1.00 / 1.00 / 1.00 / 1.00` | `~95.000` (39 calls) | `$0.0392` | `0.33×` (`≤ 0.5×`) | **105.0 / 100** (+5 thưởng) |

## 3. Phân tích hộp đen và giới hạn còn lại

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  - *Trước:* Trong `public_case_2`, sau khi bấm Thanh toán lần 1 bị lỗi `FIXABLE_FORM_ERROR` và biểu mẫu dựng lại, hai lỗi nối tiếp xảy ra: (a) nhãn `"Số tiền cọc (đ)"` kèm gợi ý `200.000` trên biểu mẫu thu ngân vô tình khớp regex Khay ví và ghi đè `deposit_amount` (`250.000` → `200.000`), và (b) thuộc tính `aria-invalid="true"` giữ nguyên trên DOM cho tới khi bấm gửi lại khiến `needs_reverify` bật lại liên tục dù Agent đã điền đủ 5 trường, dẫn tới `AGENT_GAVE_UP`. Ngoài ra ở lượt chạy thử đề ẩn #2 (`4444baf4`), `router.py` bật `use_visual_decision` cho phòng có ≥ 3 ảnh bất kỳ khiến model gọi nhầm `visual_triage_shelf` khi chưa có ảnh kệ đánh số (`VISION_FAILED`).
  - *Sau:* Khóa chặt trích xuất tài khoản/mức cọc chỉ trong Khay ví (loại trừ biểu mẫu thu ngân), mở rộng regex tổng quát cho biến thể nhãn trên đề ẩn, chỉ xóa `needs_reverify` khi đã có thao tác điền lại hợp lệ sau bước dựng lại, và chỉ bật `use_visual_decision` khi có ảnh kệ khớp `vị trí <số>` kèm bộ lọc từ chối trong `agent_loop.py`. Kết quả: `44/44` test hợp đồng & End-to-End 4 phòng đều PASS, cả `public_case_1` và `public_case_2` live đều qua 4/4 phòng với 0 lỗi phạt.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** Nếu một trang web thực tế thực hiện tấn công giao diện kiểu *clickjacking* bằng lớp phủ trong suốt `opacity >= 0.05` hoặc thay đổi nội dung mục tiêu ngay trong khoảng thời gian giữa `ref_state` và lệnh `click()` của Playwright (TOCTOU race condition), cổng an ninh tĩnh dựa trên snapshot trước click chưa thể chặn tuyệt đối mà cần thêm kiểm chứng hậu điều kiện ở tầng server hoặc xác nhận hai bước với người dùng.
