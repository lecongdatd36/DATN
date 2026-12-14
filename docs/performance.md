# Tối ưu truy vấn cho bán hàng và giỏ món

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
