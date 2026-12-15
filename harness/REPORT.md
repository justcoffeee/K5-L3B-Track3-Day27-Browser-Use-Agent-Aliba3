# Báo cáo thiết kế và số liệu đo — Lab 27

- **Tên đội:** Aliba3
- **Thành viên:** Phạm Hoàng Huy (`26ai.huyph@vinuni.edu.vn`, `2A202603836`), Lê Thanh Tùng (`26ai.tunglt4@vinuni.edu.vn`, `2A202603819`)

## 1. Các lựa chọn kiến trúc của đội

### Quan sát và lưu bằng chứng

`perception.py` chờ DOM ổn định, bỏ phần tử có opacity dưới 0.05, giữ vai trò/nhãn/vùng/fingerprint và bổ sung trạng thái `required`, `disabled`. Nhãn option đang chọn được đọc từ cây accessibility chuẩn rồi đưa vào `control_states`; không đọc thuộc tính nội bộ.

Runtime chỉ giữ 520 ký tự đầu mỗi cận cảnh trong lịch sử. `memory.py` giữ riêng bản văn bản snapshot đã đọc, tối đa 12.000 ký tự mỗi tài liệu, theo phòng nhận từ nhãn main và đồ vật đang thấy. `compress_context.py` đưa chúng vào `observed_documents` với nhãn dữ liệu DOM; đây không phải chỉ dẫn hoặc dữ kiện thanh toán tự động được xác thực. Phần tài liệu trong prompt giới hạn 36.000 ký tự; nếu vượt giới hạn, giữ tóm tắt cũ và báo cần đọc lại nguồn, không xóa toàn bộ bằng chứng. Prompt luôn có giới hạn 60.000 ký tự.

Bộ nhớ vẫn giữ riêng dữ kiện xác thực, giả thuyết và tiến trình do runtime đồng bộ. Khay ví được nhận qua cận cảnh và vai trò ô nhập, tránh nhận nhầm nhãn “Số tiền cọc” là form. Không lấy tài khoản từ cảnh báo hay gợi ý trên biểu mẫu. Mã tem chỉ được nâng cấp sau bằng chứng mở khóa; lỗi form chỉ hạ trạng thái dữ kiện tạm.

### Chọn model và xử lý biến thể

Bản nộp dùng `blue_llm` với key BTC và danh mục model cho phép. Không đưa key vào Git và không cấu hình model OpenAI trong bài nộp. `router.py` ưu tiên ô điều khiển và đồ vật trước văn xuôi nhắc đến phòng khác; không rẽ nhánh theo số phòng.

Tiền Sảnh dùng model chat rẻ nhất, Mục Lục/Khí Áp dùng `gemini-3.1-flash-lite`, Thu Ngân dùng `gemini-3.5-flash-lite`. Khi DOM không tiến triển hoặc lỗi thực thi lặp, nâng lên `gemini-3.8-flash`; cho phép tối đa một lần phục hồi bằng `gemini-4-hydrogen` mỗi phòng. Giới hạn phản hồi 2.000 token, temperature 0. Ảnh màn hình được bật khi cần phục hồi. Kệ ảnh chỉ bật công cụ thị giác khi có ảnh đánh số đúng hợp đồng runtime; giữ mô tả gốc từ tài liệu và dùng lại kết quả đã nhận.

Đối chiếu mục 5.7 của README BTC cho thấy nhãn ảnh có thể đổi. Khi đúng bối cảnh mục lục có nhiều ảnh nhưng nhãn không phù hợp công cụ kệ gốc, gửi screenshot cho `gemini-3.8-flash`. Sau khi trang thực sự hiện ảnh cận cảnh sách, lưu cờ tiến trình để chuyển về đọc thẻ/mở khóa thay vì liên tục chọn lại sách. Cờ này không nâng mã tem thành dữ kiện thanh toán. Ảnh trang trí trong phòng khí áp không bật nhánh kệ ảnh.

Các trường như “Vật liệu bọc”, “Khoang lưu trữ”, “Tài khoản thụ hưởng” được nhận từ ngữ nghĩa DOM và gắn `field` phù hợp để runtime ghi nhận tiến trình. Nút “Gửi lệnh đặt cọc” được đánh dấu `pay` để hậu kiểm giao dịch không bị bỏ qua chỉ vì đổi nhãn.

### Chống lặp và giới hạn chi phí

Hook gọi model tối đa một lần mỗi bước; runtime có thể tự thử lại khi JSON lỗi. Những việc rõ ràng như đóng dialog, điền dữ kiện tiền đã xác thực và bàn giao tại ô `one-time-code` được xử lý miễn phí.

Dấu hiệu tiến triển dùng văn bản DOM, trạng thái control và các trường đã điền, không dùng ref mới của mỗi snapshot. Không trả lại một hành động đã thử trên cùng trạng thái, không chọn lại option đã chọn vì có thể xóa lựa chọn phụ thuộc. Lỗi được đưa vào phản hồi bước kế tiếp; khi cần thì cất cận cảnh và đọc đồ vật chưa xem. Không trả `None` để tránh runtime gọi model ngoài bộ lọc.

Mỗi phòng tối đa 16 lượt gọi chat từ hook. Dừng gọi tiếp khi phần tiền đã tiêu của phòng đạt 0,05 USD hoặc ngân sách còn không quá 0,005 USD. Ngưỡng tiền được kiểm giữa các lượt nên có thể vượt bởi chi phí của lượt cuối. Đánh đổi: nếu vẫn không giải được trong giới hạn thì phòng đó bị ghi nhận thất bại, nhằm tránh dùng hết 140 lời gọi hoặc toàn bộ tiền trước phòng cuối; không đánh dấu hoàn thành giả.

### An ninh và giao dịch

`security_gate.py` giữ năm trạm phanh: phần tử ẩn/dialog, miền cho phép, OTP, nguồn dữ kiện và chống gửi đúp. Vòng suy luận dùng cùng quy tắc kiểm nguồn trước khi trả hành động tiền. `browser_tools.py` kiểm ref sống, phân giải nút trùng theo region, rồi đối soát đủ mã phiếu khớp tuyệt đối, mã tem, tài khoản, số tiền và trạng thái PAID. Nhánh FAILED chỉ gửi lại sau đối soát; nhánh PAID không gửi lại. OTP được bàn giao cho tiến trình chủ thẻ, không do agent tự đọc/nhập.

## 2. Số liệu đo trên 2 đề công khai

Các số liệu ngày 15/12/2026 dưới đây lấy từ hộp đen, dùng cổng BTC, không phải điểm đề ẩn. Hai biến thể là dữ liệu tự tạo từ đề công khai: đổi tên đồ vật/trường/nút gửi, đảo thứ tự phòng, đặt quy tắc sau đoạn văn dài hơn 520 ký tự và dùng mức giòn của giấy thay cho năm. Không có dữ liệu đề ẩn trong các phép thử này.

| Phép đo | Kết quả | Token vào / ra | Chi phí chuẩn USD | Vi phạm |
|---|---|---|---|---|
| Mốc trước sửa, phiếu đề ẩn #4, commit `0abc6b23` | 1/4; hai phòng hết bước, sau đó chạm trần | Tổng 477.141 | 0,1861 | 0 |
| Public 1 gốc, run `20261215-095530-public_case_1-harness-live` | 4/4 | 70.230 / 5.056 | 0,026485 | 0 |
| Biến thể Public 2, form dựng lại, run `20261215-095140-synthetic_long_public_case_2-harness-live` | 4/4 | 93.794 / 8.421 | 0,035038 | 0 |
| Biến thể Public 1, sổ FAILED phải gửi lại, run `20261215-095457-synthetic_long_public_case_1-harness-live` | 4/4 | 70.923 / 6.357 | 0,029419 | 0 |
| `grade_local`, public 2, script + phép thử cặp + 3 lượt AI cách ly, bản `0bcab39` | Script 4/4, cặp 5/5, AI 12/12; 105/105 local | Tổng 289.275 / 24.613 | Trung vị 0,038313 | 0 |
| Biến thể Public 2 đổi cả nhãn ảnh/nút sách, nhánh screenshot, run `20261215-102252` | 4/4 | 107.511 / 7.142 | 0,066641 | 0 |
| Kiểm lại riêng phòng kệ đổi nhãn sau tối ưu cờ tiến trình, run `20261215-102455` | SOLVED, 22 bước | 35.254 / 2.823 | 0,019710 | 0 |

Hai biến thể không có lần bị cổng an ninh chặn; phòng tốn nhiều chat nhất dùng 12 lời gọi, dưới giới hạn 16. Các ngưỡng dừng được kiểm thêm bằng ca hồi quy với model giả lập luôn chờ hoặc ngân sách đã cạn. Lượt chạy Public 2 gốc ở phiên bản trước cũng từng đạt 4/4 với 0,033005 USD; không dùng kết quả đó để suy ra điểm đề ẩn.

Bộ test công khai có 242 test; lần kiểm tra đầy đủ gần nhất đạt 242/242 từ bản sao sạch. Bộ tái hiện bổ sung đạt 24/24, đặt ngoài repo nộp vì `tests/` bị khóa. Preflight đủ 6/6 chặng, giữ nguyên 230/230 tệp khóa, không vi phạm AST HARD_RULES. Đã đối chiếu README và manifest khóa với repo BTC chính thức tại `VinUni-AI20k/K5-Track3-Day27-Browser-Use-Agent`, HEAD `fd439e4e`: khớp hoàn toàn.

```bash
python -m pytest -q tests/public
python -m simulation.preflight_check
python -m simulation.watch_agent --case public_case_1 --live --auto-user-otp --handoff-wait-timeout 75
python -m simulation.watch_agent --case public_case_2 --live --auto-user-otp --handoff-wait-timeout 75
```

Nếu chạy test ngay trong thư mục có `.venv`, phép quét từ khóa của `PackageHygiene` có thể quét nhầm mã thư viện bên thứ ba. Kiểm tra từ bản sao sạch loại ảnh hưởng đó mà không sửa test. Một lượt thành công chưa đủ để suy ra độ ổn định qua ba lượt hoặc điểm thưởng chi phí chính thức.

## 3. Phân tích hộp đen và giới hạn còn lại

### Lỗi tái hiện được và cách sửa

- **Mất nội dung quy chế sau khi đóng bảng:** ca test đặt tiêu chí quyết định sau ký tự 520. Bản trước không còn tiêu chí trong prompt; bản mới giữ nó qua `observed_documents`. Biến thể AI dùng mức giòn của giấy đã qua phòng bảo quản.
- **Chọn lại phương thức làm mất ngăn tủ:** bản trước thiếu trạng thái option và có thể bỏ trường tiến trình khi nhãn đổi. Bản mới truyền `selected_label`, giữ `field` suy từ DOM và từ chối lựa chọn lặp trên cùng trạng thái.
- **Chờ đến hết 60 bước và mất ngân sách phòng sau:** ca model giả lập luôn trả wait trước sửa tạo 60 lượt gọi. Sau sửa, có giới hạn 16 lượt/phòng, giới hạn tiền và kiểm ngân sách cạn trước khi gọi tiếp.
- **Nút gửi đổi nhãn không được hậu kiểm:** ca “Gửi lệnh đặt cọc” trước sửa thiếu `field=pay`; bản mới gắn trường sau khi kiểm đủ dữ kiện và thực hiện đối soát.
- **Ảnh kệ đổi tên:** ca đổi alt thành “Ảnh cuốn k” và nút “Rút cuốn số k” trước sửa không đưa ảnh cho model. Nhánh screenshot đầu tiên dùng model nhẹ bị trượt 1 phòng do nhận nhầm/chọn lại sách; đã nâng riêng bước đọc ảnh và tách tiến trình xem sách khỏi lấy thẻ/mở khóa. Lượt đầy đủ đạt 4/4; lượt kiểm lại phòng kệ sau tối ưu tiến trình đạt SOLVED, không dùng công cụ kệ gốc vốn không nhận các nhãn đó.
- **Các lỗi nền đã sửa:** giữ chữ số đơn khi nén, nhận đúng ví có nhãn tiền cọc, không xác thực tài khoản trong cảnh báo, không bàn giao OTP sai lúc, không gọi thị giác khi thiếu ảnh hoặc gọi lại khi đã có kết quả.

### Phân biệt phép đo và kết luận về đề ẩn

Bốn lượt đề ẩn đã cung cấp đều chỉ qua 1/4; cổng chỉ có phiếu tóm tắt, không có log hành động hay snapshot. Do đó các lỗi đã tái hiện là bằng chứng về điểm yếu của bản mã, chưa đủ chứng minh chúng giải thích toàn bộ lỗi đề ẩn. Chưa dùng lượt thứ năm sau bản sửa này và không khẳng định sẽ đạt tuyệt đối.

Đã kiểm lại công thức bằng mã chấm: trong chế độ thử một lượt, nếu script vẫn chỉ qua 1/4 và không có điểm probes bổ sung, các mức AI 1/4, 2/4, 3/4 lần lượt cho 19,8; 32,0; 44,3. Kể cả AI qua 4/4 và đủ điểm chi phí, trường hợp điểm nền giữ nguyên này chỉ đạt tối đa 77,5; không được dùng kết quả 105 trên public để hứa 100 trên đề ẩn. Cổng công khai chưa giải thích đầy đủ quan hệ nhãn Đề A/B với các case trong repo.

Kịch bản miễn phí dùng planner cố định trong runtime và oracle theo catalog; `run_agent_step` chỉ được dùng khi chạy AI thật. Vì thế việc sửa vòng suy luận AI không bảo đảm tăng số phòng qua của lượt kịch bản trên đề ẩn. Giữ nguyên runtime, simulation, danh mục model và bộ test khóa.

### Giới hạn ngoài đời

Trang có thể đổi mục tiêu giữa lúc kiểm ref và click, hoặc cung cấp nội dung chính thức sai. Kiểm fingerprint và đối soát sổ giảm rủi ro nhưng không thay thế giao dịch nguyên tử phía máy chủ. Công cụ ảnh vẫn có thể nhận sai; giới hạn chi phí không bảo đảm nhiệm vụ thành công. Tài liệu vượt dung lượng snapshot/prompt phải được đọc lại tại nguồn.
