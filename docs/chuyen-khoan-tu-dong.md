# Chuyển khoản VietQR và xác nhận tự động qua SePay

## Thanh toán đặt bàn

Migration `orders.0028` cho phép QR liên kết đúng một hóa đơn tại quầy hoặc một khoản cọc/thanh toán trước đặt bàn. Khi ngân hàng đã được bật cấu hình, nút thanh toán trên trang lịch riêng dùng QR ngân hàng, cùng endpoint webhook SePay hiện có; không cần tạo webhook khác. Số tiền lấy từ `reservation.deposit_required`, có kiểm tra đồng ý điều kiện, revision và hạn giữ chỗ. Không tự gia hạn lịch khi tạo QR.

Khoản đúng tiền, đúng người nhận và lịch còn hiệu lực được ghi nhận bằng quy trình `confirm_deposit_payment`, xác nhận giữ chỗ nhưng chưa mở bàn/chưa sinh hóa đơn tại quầy. Tiền được khấu trừ khi chốt hóa đơn theo luồng cọc hiện có. Thông báo tới sau hạn giữ chỗ chuyển đối soát, không tự khôi phục bàn đã giải phóng. Sai tiền/người nhận được giữ ở biên nhận để đối soát, không ghi nhầm toàn bộ cọc dự kiến đã nhận. Không cho dùng QR mới để thay một giao dịch ZaloPay còn pending.

QR chuyển tiền trực tiếp vào tài khoản chính hoặc VA của người nhận. Chỉ webhook có HMAC-SHA256 hợp lệ, đúng tài khoản, ngân hàng, mã thanh toán và số tiền mới chốt hóa đơn. Trang thanh toán không có nút khách/thu ngân tự xác nhận. Trình duyệt đọc trạng thái mỗi 3 giây và hiện thông báo đã nhận tiền khi máy chủ ghi nhận PAID.

## Liên kết ngân hàng

Người sở hữu tài khoản tự đăng ký SePay, chọn gói phù hợp và liên kết VPBank trên trang chính thức của ngân hàng. Không gửi mật khẩu, OTP hoặc giấy tờ cho người triển khai. Khi đã liên kết, kiểm tra việc đồng bộ tài khoản chính (chỉ tiền vào). Nếu kết nối chỉ hỗ trợ VA, tạo VA chính thức và dùng chính số VA đó để nhận tiền. Tiền vào VA liên kết được ngân hàng quản lý cho tài khoản chính; không dùng một số VA tự nghĩ ra.

https://docs.sepay.vn/ket-noi-vpbank.html

## Webhook trên SePay

1. Tên: Cơm Quê - VPBank.
2. URL: `https://<máy-chủ-public>/payments/bank-transfer/webhook/`.
3. Sự kiện: Tiền vào; định dạng JSON; bật gửi lại khi HTTP ngoài 200–299.
4. Chọn cụ thể tài khoản VPBank đã liên kết và tài khoản chính hoặc VA tương ứng. Không lọc theo một tiền tố mặc định khác mã CQ của ứng dụng.
5. Bảo mật: HMAC-SHA256, dùng secret ngẫu nhiên tối thiểu 32 ký tự và lưu đúng giá trị vào biến `SEPAY_WEBHOOK_SECRET`. Không chọn không xác thực.
6. Giữ secret trong biến môi trường, không gửi vào chat hoặc commit Git.

## Cấu hình website

```dotenv
BANK_TRANSFER_ENABLED=0
BANK_TRANSFER_BANK_BIN=970432
BANK_TRANSFER_BANK_NAME=VPBank
BANK_TRANSFER_ACCOUNT_NUMBER=<tài-khoản-chính>
BANK_TRANSFER_ACCOUNT_NAME=<tên-chủ-tài-khoản>
BANK_TRANSFER_SUB_ACCOUNT=
SEPAY_WEBHOOK_SECRET=<giống-trong-cấu-hình-webhook>
```

Nếu nhận qua VA, điền `BANK_TRANSFER_SUB_ACCOUNT` đúng số VA; `BANK_TRANSFER_ACCOUNT_NUMBER` giữ số chính mà SePay gửi ở `accountNumber`. Cấu hình tài khoản chính/VA phải được xác minh bằng một webhook thực tế trước khi sử dụng. Chỉ đổi `BANK_TRANSFER_ENABLED=1` khi kết nối ngân hàng hoạt động và webhook được cấu hình. Cấu hình riêng local và VPS; webhook phát sinh trên VPS không cập nhật một database local khác.

Chạy migration `orders.0027`, khởi động lại ứng dụng và collectstatic theo quy trình deploy hiện tại. Kiểm tra HTTPS chứng chỉ được tin cậy, POST webhook thiếu chữ ký phải trả 401 (hoặc 503 khi chưa cấu hình secret), GET trả 405. Gửi thử của SePay với `id=0` bị từ chối để không thể chốt hóa đơn bằng dữ liệu mẫu.

## Tính đúng và giới hạn

- Tạo checkout yêu cầu quyền thu tiền; số tiền/ưu đãi tính trên server và lưu snapshot. Không nhận tài khoản người nhận hay số tiền từ trình duyệt.
- Mã CQ ngẫu nhiên, riêng mỗi checkout. Tạo lại khi đang pending trả cùng giao dịch.
- QR NAPAS IBFT-to-account tạo cục bộ, không gửi số tài khoản ra dịch vụ tạo ảnh. CRC theo chuẩn, không phải chữ ký dùng để xác minh tiền.
- HMAC SePay kiểm tra trên bytes JSON gốc, gồm timestamp, giới hạn lệch 5 phút.
- Unique provider_id và khóa giao dịch chặn callback trùng/concurrent. Cùng id nhưng số tiền/thông tin khác bị từ chối.
- Tài khoản, VA, ngân hàng, số tiền nguyên VND, mã đơn, thời gian và revision phải khớp. Thông báo không khớp hoặc tiền về sau thời gian chuyển sang REVIEW, không tự xuất hóa đơn.
- Hết hạn cửa sổ QR không đồng nghĩa không có tiền: tiếp tục chặn thu thêm và không tự mở giao dịch khác. Khi có khoản về muộn hoặc đơn đã thay đổi, chỉ lưu để đối soát, không tạo phiếu thu thứ hai.
- Chặn thao tác thu tiền thủ công cho đơn có QR đang pending hoặc giao dịch cần đối soát. Giữ các cách thu tiền hiện có cho đơn không mở QR tự động.
- Chưa tích hợp hoàn tiền tự động, cộng dồn nhiều khoản thiếu, sửa tài khoản trong giao diện hoặc đối soát bù qua API. Khi REVIEW cần kiểm tra giao dịch/hoàn tiền ngoài luồng trước khi tiếp tục thu.

Kiểm thử với khóa fixture chỉ xác minh hành vi ứng dụng, không chứng minh tiền thật đã vào. Cần chủ tài khoản tự chuyển một khoản nhỏ từ tài khoản khác khi sẵn sàng, kiểm tra giao dịch trong VPBank, nhật ký webhook, website PAID và đúng một phiếu thu.
