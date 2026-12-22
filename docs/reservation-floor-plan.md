# Khách chọn bàn trên sơ đồ

Khách nhập thông tin cuộc hẹn tại `/reservations/online/`, sau đó sang trang riêng `/reservations/online/chon-ban/` để chọn tầng và chọn bàn ngay trên cùng sơ đồ. Các nút tầng đổi mặt bằng tại chỗ, không tải lại trang và vẫn giữ bàn đang chọn. Khu vực được ghi nhận theo bàn khách chọn. Tiếp theo mới chọn đặt món trước hoặc chỉ đặt bàn và xác nhận. Trang xác nhận có liên kết **Đổi bàn** để quay lại lựa chọn mà vẫn giữ thông tin và giỏ món.

Trang chọn bàn dùng mô hình nhìn từ trên xuống, thao tác như chọn ghế rạp phim: bấm trực tiếp vào bàn có ghế xung quanh, xem thông tin ở bảng cuộc hẹn bên cạnh và tiếp tục. Màu xanh là bàn còn trống, đỏ rượu là bàn đang chọn, xám là bàn không khả dụng, vàng là bàn không đủ chỗ. Có nút phóng to, thu nhỏ và vừa màn hình; trên điện thoại có thể cuộn sơ đồ sau khi phóng to. Có thể chọn từ danh sách nếu không dùng JavaScript.

## Mô hình nhà hàng đã thiết kế

Mô hình sử dụng danh mục bàn hiện tại, với tầng 2 được bổ sung theo yêu cầu:

- Tầng trệt: T01–T04 trong khu chung; VIP01–VIP02 trong khu riêng bên phải. Có cửa vào, quầy đón khách, cầu thang và cửa sổ.
- Lầu 1: giữ các bàn L01–L06 đang dùng, có khu cửa sổ, lối đi ở giữa và góc trà/nước.
- Lầu 2: thêm 4 bàn L201–L204, sức chứa lần lượt 4, 4, 6, 8 người.
- T01, T03, L02, L04 cạnh cửa sổ; T02, L01 ở trung tâm; T04 gần lối vào; L03, VIP01, VIP02 ở góc riêng tư.

Khung gỗ, kính cửa sổ, cây, cầu thang và quầy được vẽ bằng SVG; các bàn và trạng thái vẫn là nút tương tác riêng. Migration `seating.0007` chỉ bố trí bàn chưa có tọa độ. Migration `seating.0008` bổ sung tầng 2 cùng 4 bàn, giữ nguyên bàn và lịch hiện có.

## Cấu hình sơ đồ thực tế

1. Vào **Khu vực → Sửa**: nhập tầng (0 = trệt), chọn phía cửa sổ nếu có. Nhiều khu vực có thể cùng một tầng.
2. Vào **Bàn → Sửa**: chọn vị trí (cạnh cửa sổ, trung tâm, sát tường, lối vào, riêng tư, ngoài trời).
3. Nhập cột 1–6 từ trái sang phải và hàng 1–12 từ trên xuống dưới. Mỗi ô chứa một bàn đang sử dụng trong cùng khu vực. Bỏ trống cả hai nếu chưa có vị trí thực tế.

Bàn mới chưa có tọa độ được bố trí minh họa vào ô còn trống của mô hình. Có thể sửa hàng/cột và mô tả vị trí trong quản lý để cố định chỗ ngồi. Migration nhận biết tên khu vực rõ tầng như “Lầu 1”, “Tầng 2”; các khu vực còn lại mặc định tầng trệt.

## Giữ đúng bàn khách chọn

- Khách chọn một bàn trên sơ đồ hoặc bấm **Để Cơm Quê chọn giúp tôi** để dùng thuật toán tự xếp bàn hiện tại.
- Bàn được kiểm tra lại trong cùng khóa lịch khi gửi yêu cầu hoặc chấp nhận bản chốt. Nếu đã bị người khác đặt, hệ thống báo chọn lại; không tự đổi sang bàn khác.
- Với món chuẩn bị theo giờ hẹn, lưu bàn mong muốn trong lúc chờ nhà hàng xem xét; chỉ giữ bàn khi khách chấp nhận bản chốt. Bàn được kiểm tra lại tại thời điểm đó.
- Ghép bàn/phòng riêng tiếp tục cần nhà hàng xác nhận, không chọn một bàn cụ thể qua sơ đồ.
- API `so-do-ban/` chỉ trả vị trí, sức chứa và tình trạng khả dụng theo thời gian, không trả thông tin khách. Sơ đồ cập nhật mỗi 30 giây và khi đổi thông tin cuộc hẹn.

## Kiểm tra

```powershell
.venv/Scripts/python.exe scripts/run_tests.py apps.reservations apps.seating apps.bookings
.venv/Scripts/python.exe manage.py collectstatic --noinput
.venv/Scripts/python.exe scripts/verify_reservations_browser.py --floor-plan-only
```

Browser test dùng database UUID riêng và Chrome headless, kiểm tra chọn tầng/bàn, giữ lựa chọn qua các bước, bàn bận, và bố cục ở 1440px/390px. Ảnh nằm trong `artifacts/reservations/browser/guest-floor-plan-*.png`.

Ảnh kiểm thử có dữ liệu mẫu riêng, không dùng để khẳng định số bàn của trang đang chạy. Để chụp đúng danh mục local tại cổng 8000, chạy:

```powershell
.venv/Scripts/python.exe scripts/capture_restaurant_model.py
```

Lệnh chỉ lưu nháp để mở sơ đồ, không gửi đặt bàn. Các ảnh `restaurant-model-ground-desktop.png`, `restaurant-model-floor-1-desktop.png`, `restaurant-model-floor-2-desktop.png` và metadata `restaurant-model-live.json` được tạo từ trang local. Browser test ghi ảnh mẫu vào `test-restaurant-model-ground-desktop.png` để không ghi đè ảnh local.
