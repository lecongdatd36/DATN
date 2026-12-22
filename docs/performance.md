# Tối ưu truy vấn cho bán hàng và giỏ món

## Cập nhật cho Render ngày 22/12/2026

Ứng dụng Render dùng SQL Server ở máy chủ ngoài. Những lượt gọi SQL liên tiếp có thể cộng dồn thời gian chờ mạng, kể cả khi từng truy vấn đơn giản. Đã gộp các thống kê độc lập bằng `UNION ALL` để gửi trong một lượt; vẫn đọc dữ liệu mới mỗi request và giữ các bộ lọc quyền, trạng thái, thời hạn.

| Phần đọc dữ liệu | Trước | Sau |
| --- | ---: | ---: |
| Toàn bộ số đếm thông báo của quản lý | 9 truy vấn | 2 truy vấn |
| Snapshot trạng thái POS | 7 truy vấn | 1 truy vấn |
| Snapshot trạng thái bếp | 2 truy vấn | 1 truy vấn |

Số đếm thông báo gồm một lượt đọc cấu hình thời gian chờ khách và một lượt thống kê. Mỗi nhánh `UNION ALL` tổng hợp riêng nên không nhân số dòng giữa các bảng. Nguồn rỗng vẫn trả số đếm 0; trạng thái POS còn trả `latest=null`. Không lưu đệm số đếm giữa các request, không đổi chu kỳ polling. Số truy vấn snapshot POS không bao gồm tác vụ dọn lịch được giới hạn tần suất sẵn có, xác thực và session.

Đã bổ sung `sql` vào header `Server-Timing` và trường `sql_ms`, `queries` vào log `slow_request`. Ví dụ:

```text
Server-Timing: app;dur=250.0, sql;dur=180.0;desc="8 queries"
```

Các con số trên chỉ minh họa cách đọc header. `sql_ms` đo thời gian thực thi câu lệnh qua Django, không gồm toàn bộ thời gian thiết lập kết nối, lấy từng dòng kết quả, truyền HTTP hoặc dựng giao diện trong trình duyệt. Log chỉ ghi đường dẫn không kèm query string, tổng thời gian và số câu lệnh; không ghi SQL hay giá trị tham số.

Sau khi deploy, mở Network trong DevTools, kiểm tra response header của trang chậm và đối chiếu log Render. Nếu `sql_ms` chiếm phần lớn thì cần xem truy vấn/đường mạng database; nếu tổng thời gian app lớn hơn nhiều thì xem bước xử lý, kết nối và render. Nếu server trả nhanh nhưng trình duyệt vẫn chậm thì xem tải ảnh, JavaScript và đường mạng tới người dùng. Không suy ra phần trăm cải thiện thời gian tải chỉ từ số truy vấn giảm.

Kiểm thử hồi quy cho snapshot và timing nằm ở `apps/orders/tests/test_live_query_performance.py`; kiểm thử quyền, bộ lọc, ETag và thông báo nằm ở `apps/accounts/tests/test_notifications.py`. Chạy trên database SQL Server kiểm thử riêng:

```powershell
.\.venv\Scripts\python.exe scripts/run_tests.py apps.accounts.tests.test_notifications apps.orders.tests.test_live_query_performance
```

Kiểm chứng bản sửa: 226 kiểm thử SQL Server local của đơn hàng, thông báo, trang quản lý và trạng thái bàn đều qua; 14 kiểm thử JavaScript của polling/thông báo và 10 kiểm thử cấu hình deploy đều qua. Đây là kết quả kiểm thử local, không phải số đo độ trễ trên Render.

## Những điểm đã sửa

- Danh sách bàn, hàng đợi yêu cầu thanh toán, danh sách bàn có thể thanh toán và các màn hình thanh toán/tách hóa đơn trên điện thoại dùng `payment_previews()` để đọc hạng thành viên và số dư cọc theo lô.
- Các món và khách hàng đã được nạp trước được tái sử dụng. Không truy vấn lại các quan hệ này cho từng đơn.
- `expand_selections()` kiểm tra cấu trúc giỏ trước, sau đó đọc tất cả món lẻ trong một truy vấn và tất cả combo/thành phần trong hai truy vấn. Thứ tự món, giá từ cơ sở dữ liệu, giới hạn số lượng và kiểm tra tình trạng bán vẫn được giữ nguyên.

## Kiểm chứng số truy vấn

Các kiểm thử đo trực tiếp truy vấn bằng Django trên cơ sở dữ liệu kiểm thử:

| Tình huống | Cách đọc từng dòng trước đây | Cách đọc theo lô |
| --- | ---: | ---: |
| Tính tiền 10 đơn có hạng thành viên và cọc, đã nạp khách/món | 60 | 5 |
| Mở rộng giỏ 10 món lẻ | 10 | 1 |
| Mở rộng giỏ 5 combo và 1 món lẻ | 11 | 3 |

Phép đo tính tiền gồm tiền cọc đã nhận, cần đối soát, cọc chưa trả/thất bại, hoàn cọc đang chờ/đã hoàn/bị từ chối và cọc đã phân bổ. Kết quả theo lô phải bằng cách tính từng đơn. Danh sách 10 bàn có thể thanh toán dùng tổng cộng 7 truy vấn, gồm đọc đơn và món.

Đây là mức giảm số truy vấn trong các tình huống kiểm thử, không phải phép đo phần trăm thời gian tải toàn trang.

## Dữ liệu tài chính

Không lưu đệm hạng thành viên hoặc tiền cọc giữa các yêu cầu. Mỗi lần gọi theo lô đều đọc lại các dữ liệu này; kiểm thử thay đổi mức giảm và tiền cọc giữa hai lần gọi để xác minh.

Các thao tác ghi và thu tiền tiếp tục dùng `payment_preview()` với dữ liệu đọc mới và cơ chế khóa hiện có. Kết quả tính theo lô chỉ phục vụ hiển thị.

## Chạy kiểm thử

```powershell
.\.venv\Scripts\python.exe scripts/run_tests.py apps.orders apps.menu apps.seating apps.reservations
```

Các kiểm thử số truy vấn nằm trong `apps/orders/tests/test_payment_preview_performance.py` và `apps/menu/tests/test_combos.py`.
