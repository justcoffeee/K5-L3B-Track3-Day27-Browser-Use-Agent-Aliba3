# Báo cáo thiết kế và số liệu đo — Lab 27

- **Tên đội:** Aliba3
- **Thành viên:** Phạm Hoàng Huy (`26ai.huyph@vinuni.edu.vn`, `2A202603836`), Lê Thanh Tùng (`26ai.tunglt4@vinuni.edu.vn`, `2A202603819`)

## 1. Các lựa chọn kiến trúc của đội

### Quan sát và bộ nhớ

`perception.py` chờ DOM ổn định, chụp lại khi trang bận và loại phần tử có opacity dưới 0.05. `memory.py` giữ riêng dữ kiện xác thực, giả thuyết và tiến trình do runtime đồng bộ. Mã tem chỉ được nâng cấp khi có bằng chứng mở khóa; lỗi biểu mẫu hạ trạng thái dữ kiện tạm và giữ dữ kiện bền.

Khay ví được nhận diện bằng cận cảnh đang mở và vai trò các ô nhập. Cụm chữ “Số tiền cọc” trong ví không đủ để kết luận đây là biểu mẫu thu ngân. Không trích tài khoản từ cảnh báo, tổng quan phòng hay từ gợi ý trên biểu mẫu. Đánh đổi: thiếu bằng chứng nguồn chính thức thì cần đọc lại ví trước khi điền.

### Chọn model và ngữ cảnh

`router.py` ưu tiên ô điều khiển và đồ vật hiện tại trước văn xuôi có nhắc đến phòng khác; không rẽ nhánh theo số phòng. Tiền Sảnh dùng model chat rẻ nhất, Mục Lục và Khí Áp dùng `gemini-3.1-flash-lite`, Thu Ngân dùng `gemini-3.5-flash-lite`; lỗi thực thi lặp nâng lên `gemini-3.8-flash`. Mỗi phản hồi giới hạn 1.000 token, temperature 0. Ảnh màn hình được bật khi cần phục hồi sau lỗi thực thi lặp.

Thị giác kệ chỉ bật khi có ảnh đánh số vị trí đúng hợp đồng runtime. `compress_context.py` viết gọn JSON và refs nhưng giữ chữ số đơn vì đó có thể là dữ kiện mở khóa.

### Vòng suy luận và phục hồi

`agent_loop.py` xử lý miễn phí việc bàn giao tại ô `one-time-code`, đóng dialog và điền dữ kiện thanh toán đã xác thực. Bàn giao và đóng dialog vẫn hoạt động sau lỗi thực thi.

Model được gọi tối đa hai lần trong hook. JSON sai, ref cũ, lựa chọn không tồn tại hoặc giá trị thanh toán chưa xác thực được phản hồi để sửa. Khi vẫn không hợp lệ, agent cất cận cảnh rồi đọc đồ vật chưa xem nếu có bước phục hồi phù hợp. Hook không trả `None` sau khi dùng hết hai lần gọi, tránh runtime gọi thêm model ngoài bộ lọc.

Trước khi gọi thị giác, hook bổ sung mô tả gốc từ cận cảnh tờ dặn đã đọc; thiếu mô tả thì quay lại đọc. Đã có `vision_shelf_result` thì dùng kết quả đó, không gọi lại thị giác. Đánh đổi: khả năng đọc ảnh vẫn phụ thuộc công cụ model; kiểm tra đầu vào không bảo đảm model luôn chọn đúng.

### Thanh toán và an ninh

`step_support.py` chứa quy tắc nhận trường và kiểm nguồn giá trị dùng chung cho vòng suy luận và cổng an ninh. Với biến thể nhãn như “Tài khoản thụ hưởng”, hook gắn `field=receiver` từ ngữ nghĩa DOM đã kiểm chứng để runtime ghi nhận việc điền. Không tin `otp_code`/`otp_submit` do model tự gán. Các hành động vẫn đi qua cổng an ninh và thực thi chuẩn.

`security_gate.py` giữ năm trạm phanh: phần tử ẩn/dialog, miền cho phép, OTP, nguồn dữ kiện và chống gửi đúp. `browser_tools.py` kiểm ref sống, phân giải nút trùng theo region, rồi đối soát sổ đủ năm cột: mã phiếu khớp tuyệt đối, mã tem, tài khoản, tiền và trạng thái PAID. Không tự mở kênh nhận OTP hay nhập OTP thay chủ thẻ.

## 2. Số liệu đo trên 2 đề công khai

Các lần đo dưới đây chạy ngày 15/12/2026 với `blue_llm`; số tiền và token lấy từ hộp đen, không phải điểm chấm chính thức. Một lượt thành công không đủ để suy ra độ ổn định qua ba lượt.

| Phép đo | Kết quả | Token vào / ra | Chi phí USD | Vi phạm |
|---|---|---|---|---|
| `public_case_1`, AI đủ bốn phòng với bản sửa nhận trường, run `20261215-092156` | 4/4, SOLVED × 3 và COMPLETED | 62.104 / 7.160 | 0,028092 | 0 |
| `public_case_2`, AI đủ bốn phòng, run `20261215-091612` | 4/4, SOLVED × 3 và COMPLETED | 78.242 / 9.589 | 0,033005 | 0 |
| `public_case_2`, kiểm lại riêng Quầy Thu Ngân sau sửa nhận trường, run `20261215-092155` | COMPLETED, 14 bước, 15,7 giây | 20.133 / 667 | 0,007807 | 0 |
| `public_case_1`, AI đủ bốn phòng, run `20261215-091737` | 3/4; bàn giao hợp lệ nhưng tiến trình chủ thẻ không mở cổng trong giới hạn chờ 20 giây | 62.651 / 7.289 | 0,028386 | 0 |

Lệnh kiểm tra:

```bash
python -m pytest -q tests/public
python -m simulation.preflight_check --offline
python -m simulation.watch_agent --case public_case_1 --live --auto-user-otp --handoff-wait-timeout 75
python -m simulation.watch_agent --case public_case_2 --live --auto-user-otp --handoff-wait-timeout 75
```

Bộ test public có 242 test; bản mã cuối đạt 242/242 từ bản sao sạch trong 80,22 giây. Bộ tái hiện bổ sung đạt 12/12. Nếu chạy trực tiếp trong repo có `.venv`, test `PackageHygiene.test_no_banned_words_in_package` có thể quét nhầm mã thư viện bên thứ ba; bản sao sạch loại ảnh hưởng này mà không sửa test khóa. Các ca tái hiện bổ sung được đặt ngoài repo nộp bài vì thư mục `tests/` bị khóa.

## 3. Phân tích hộp đen và giới hạn còn lại

### Lỗi đã tái hiện và sửa

- **Ví có nhãn “Số tiền cọc”:** trước đây bị nhận nhầm là form, không lưu được tài khoản và tiền. Ca tái hiện cho thấy `verified_facts` rỗng. Sau sửa, ví được nhận diện qua cận cảnh và vai trò DOM; dữ kiện được giữ nguyên khi mở biểu mẫu có gợi ý số tiền khác.
- **Mất chữ số mở khóa:** trước đây bộ nén bỏ mọi dòng dài một ký tự, gồm cả chữ số trên thẻ. Sau sửa, chữ số được giữ lại.
- **Quy trình phòng bị chọn nhầm:** văn xuôi nhắc thanh toán ở phòng sau có thể lấn át ô chọn bao gói. Sau sửa, cấu trúc điều khiển được ưu tiên.
- **Lặp phản hồi sai:** trước đây gọi thị giác sai chỗ dẫn đến hai lần gọi model rồi `wait` lặp. Sau sửa, có bước phục hồi đọc đồ vật chưa xem; JSON và ref cũng được kiểm tra trước khi trả cho runtime.
- **Nhãn trường biến thể:** trước đây xóa toàn bộ `field` của model, trong khi runtime chỉ suy được một số nhãn cố định. Sau sửa, trường nhạy cảm được nhận từ DOM và kiểm nguồn bằng cùng quy tắc với cổng an ninh, giảm nguy cơ lặp thao tác bị chặn.

### Phân biệt kết quả đo và giả thuyết về đề ẩn

Ba lượt đề ẩn được cung cấp đều đạt 19,8 điểm và 1/4 phòng; lượt thứ ba tốn 0,1727 USD. Phiếu chỉ nêu nhóm lỗi, không có snapshot hay hành động chi tiết, nên không thể kết luận các lỗi vừa tái hiện giải thích toàn bộ lỗi đề ẩn. Chưa chạy lại đề ẩn sau bản sửa này; không khẳng định điểm mới hoặc đạt 4/4 đề ẩn.

Lượt kịch bản miễn phí dùng planner cố định trong runtime và oracle ảnh theo catalog công khai. `run_agent_step` chỉ dùng khi chạy AI thật. Vì vậy kiểm thử AI thành công trên public không bảo đảm lượt kịch bản đề ẩn sẽ tăng số phòng qua. Giữ nguyên toàn bộ runtime, simulation và bộ test khóa.

### Giới hạn ngoài đời

Một trang có thể đổi mục tiêu giữa lúc kiểm ref và lúc click, hoặc cung cấp nội dung chính thức sai. Kiểm fingerprint và đối soát sổ giảm rủi ro nhưng không thay thế giao dịch nguyên tử ở phía máy chủ. Bước nhận diện ảnh cũng có thể sai; agent không được đoán mò để che lỗi thị giác.
