# Hệ thống quản lý nhà hàng Cơm Quê

## Giới thiệu
Đồ án xây dựng website quản lý hoạt động nhà hàng, hỗ trợ khách hàng đặt bàn, xem thực đơn và gọi món; đồng thời hỗ trợ nhân viên, quản lý và quản trị viên xử lý các nghiệp vụ tại nhà hàng.

## Chức năng chính
- **Khách hàng:** xem thực đơn, đặt bàn, chọn món trước và gọi món bằng QR.
- **Nhân viên:** tiếp nhận khách và yêu cầu QR, xử lý đơn hàng, phục vụ, bếp, thanh toán, kho và chấm công theo quyền được cấp.
- **Quản lý:** quản lý bàn, thực đơn, nhân viên, kho và hoạt động kinh doanh.
- **Quản trị viên:** quản lý tài khoản, phân quyền và cấu hình hệ thống.
- **Thanh toán:** hỗ trợ tiền mặt, chuyển khoản và ZaloPay; tiền cọc được áp dụng theo quy trình đặt món trước.
- **Thống kê:** tổng hợp doanh thu, hóa đơn, đặt bàn, món bán chạy, thanh toán và hoạt động kho theo khoảng ngày; cho phép xuất báo cáo PDF.
- **AI:** gợi ý món phù hợp với giỏ hàng bằng Apriori, hỗ trợ tư vấn thực đơn và tham khảo dự báo số đơn.

## Công nghệ
Ứng dụng sử dụng Python và Django; giao diện được xây dựng bằng Django Templates, HTML, CSS, Bootstrap và JavaScript. Cấu hình cơ sở dữ liệu hỗ trợ PostgreSQL và SQL Server.

## Chạy ứng dụng
Tạo môi trường Python, cài các thư viện trong requirements.txt, cấu hình biến môi trường theo tệp mẫu, chạy migration rồi khởi động bằng:
