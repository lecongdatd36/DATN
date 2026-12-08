# Xuất báo cáo PDF

Các màn hình báo cáo có nút **Xuất PDF** để tải file trực tiếp. Hóa đơn và phiếu
tạm tính có nút **Tải PDF** tại trang in. Chọn bộ lọc, bấm xem/lọc, rồi xuất;
bảng công và lịch làm việc cho phép xuất ngay bằng bộ lọc đang nhập.

## Phạm vi

| Nhóm | Nội dung xuất được |
| --- | --- |
| Tổng quan | Doanh thu theo ngày, trạng thái đơn, món bán nhiều, lịch đặt, nguyên liệu và dữ liệu được phép xem |
| Báo cáo vận hành | Doanh thu, hoàn tiền, giá vốn, lãi gộp, dòng tiền, cọc, phương thức thu, tình hình phục vụ, món và bàn đứng đầu, toàn bộ bút toán hóa đơn/hoàn tiền trong kỳ |
| AI | Dự báo bảy ngày, sai số so với cơ sở, nguồn dữ liệu và tình trạng cập nhật; chất lượng Apriori và toàn bộ luật; giỏ món xuất từ ứng dụng |
| Kho | Tồn theo bộ lọc, khả năng phục vụ theo định mức, sử dụng nguyên liệu trong ngày và toàn bộ giao dịch, danh sách/chi tiết phiếu nhập, danh sách/chi tiết kiểm kê, hao hụt, định mức và giá vốn món |
| Tài chính | Danh sách/chi tiết ca thu ngân, hoàn tiền theo tìm kiếm, đối soát ZaloPay, danh sách hóa đơn theo tìm kiếm/trạng thái |
| Chứng từ bán hàng | Hóa đơn đã thanh toán và phiếu tạm tính |
| Nhân sự | Lịch phân ca, bảng công tổng hợp và chi tiết ca, chi tiết xử lý công, lịch và công cá nhân |

PDF lấy toàn bộ kết quả phù hợp, kể cả các dòng ở trang tiếp theo. Danh sách
Top 5/Top 10 vẫn giữ giới hạn và nhãn tương ứng với màn hình. Các trang danh
sách phiếu nhập, kiểm kê, hao hụt và ca thu ngân xuất toàn bộ hồ sơ được phép
xem thay vì giới hạn 50/100 dòng gần nhất của giao diện.

## Quyền và cách ghi nhận

- Xuất PDF dùng cùng quyền và phạm vi dữ liệu với màn hình; không cấp thêm quyền.
  Thu ngân chỉ xem ca của mình; chỉ quản lý được xem đối soát; lịch cá nhân chỉ
  xuất dữ liệu của chính người đăng nhập.
- Bộ lọc ngày không hợp lệ trả HTTP 400, không chuyển sang xuất toàn bộ dữ liệu.
- File có thời gian xuất theo múi giờ ứng dụng, người xuất và số trang. Phông
  DejaVu Sans được nhúng để hiển thị tiếng Việt trên Windows/Linux.
- Doanh thu tổng hợp đã điều chỉnh hoàn, trong khi bảng doanh số món/ngày và
  cơ cấu phương thức giữ cơ sở trước hoàn như màn hình. PDF ghi chú các khác biệt.
  Bút toán hoàn của hóa đơn kỳ trước được ghi âm theo ngày hoàn.
- Ca đã chốt sử dụng `totals_snapshot`; PDF không tính lại số bàn giao lịch sử.
  Phiếu kiểm kê nháp chỉ xuất dữ liệu đã lưu và không khẳng định tồn khi chốt.
- Xuất không huấn luyện AI, chốt phiếu, duyệt công hoặc ghi thay đổi nghiệp vụ.
  Phản hồi PDF dùng `Cache-Control: private, no-store`.

## Cài đặt và kiểm tra

`requirements.txt` bao gồm ReportLab. Không cần cài trình duyệt, LibreOffice
hay dịch vụ xuất PDF trên máy chủ. Phông và giấy phép nằm ở `core/pdf_fonts/`.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:DJANGO_SETTINGS_MODULE='QLNH.test_settings'
.\.venv\Scripts\python.exe scripts\run_tests.py apps.reports.tests.test_pdf_exports
```

Để tạo mẫu kiểm tra bố cục, cài thêm `pypdf` và `PyMuPDF`, rồi chạy:

```powershell
.\.venv\Scripts\python.exe scripts\verify_pdf_exports.py
```

Script tạo cơ sở dữ liệu kiểm thử UUID riêng và xóa sau khi hoàn thành. Mẫu
PDF, ảnh từng trang, contact sheet và kết quả kiểm tra nằm trong
`artifacts/pdf-export-qa/`; dữ liệu của các mẫu là dữ liệu kiểm thử.

Các đường dẫn màn hình nhận `?export=pdf`. Mã xuất dùng ngữ cảnh đã kiểm tra
quyền của view và bộ dựng trong `core/pdf.py`. Định nghĩa nội dung nằm tại
`apps/{reports,inventory,orders,workforce}/pdf_exports.py`.
