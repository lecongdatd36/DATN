from core.pdf import Report, day, money, moment, number, username


def shifts_report(context, request):
    report = Report("Báo cáo ca thu ngân", "ca-thu-ngan.pdf", "Các ca thuộc phạm vi quyền truy cập của người xuất.", wide=True)
    report.note("Tiền cọc khấu trừ không cộng lại vào tiền mặt bàn giao. Ca chưa chốt chưa có số thực đếm và chênh lệch.")
    report.table("Toàn bộ ca thu ngân được phép xem", ["Ca", "Thu ngân", "Mở ca", "Chốt ca", "Trạng thái", "Đầu ca", "Thực đếm", "Chênh lệch"],
                 [[f"CA{row.pk:06d}", username(row.cashier), moment(row.opened_at), moment(row.closed_at), row.get_status_display(), money(row.opening_amount), money(row.counted_amount), money(row.difference)] for row in context["shifts"]], widths=(1, 1.2, 1.7, 1.7, 1.7, 1.3, 1.3, 1.3), numeric=(5, 6, 7))
    return report


def shift_report(context, request):
    shift, totals = context["shift"], context["totals"]
    report = Report(f"Bàn giao ca thu ngân CA{shift.pk:06d}", f"ca-thu-ngan-{shift.pk:06d}.pdf")
    report.note(f"Thu ngân: {username(shift.cashier)}. Trạng thái: {shift.get_status_display()}. Mở: {moment(shift.opened_at)}. Chốt: {moment(shift.closed_at)}.")
    report.note("Ca đang mở: số liệu tại thời điểm xuất." if shift.status == "OPEN" else "Ca đã chốt: sử dụng bản chụp số liệu được lưu khi chốt ca.")
    report.table("Kiểm đếm và bàn giao", ["Chỉ tiêu", "Giá trị"], [
        ["Tiền mặt đầu ca", money(shift.opening_amount)], ["Tiền mặt theo hệ thống", money(totals.get("expected_cash"))],
        ["Tiền mặt thực đếm", money(shift.counted_amount)], ["Chênh lệch", money(shift.difference)],
    ], numeric=(1,))
    report.table("Thu và hoàn theo phương thức", ["Phương thức", "Đã thu", "Đã hoàn trong ca"],
                 [[row["label"], money(row["received"]), money(row["refunded"])] for row in context["method_totals"]], numeric=(1, 2))
    report.note(f"Ghi chú đầu ca: {shift.note or '-'}")
    report.note(f"Bàn giao / lý do chênh lệch: {shift.closing_note or '-'}")
    report.note(f"Quản lý xác nhận: {username(shift.reviewed_by) if shift.reviewed_by_id else 'Chưa xác nhận'}; {moment(shift.reviewed_at)}. {shift.review_note}")
    report.table("Nhật ký ca", ["Thời gian", "Người thực hiện", "Thao tác", "Nội dung"],
                 [[moment(row.created_at), username(row.actor), row.action, row.description] for row in context["logs"]], widths=(1.5, 1.2, 1.5, 3))
    return report


def refunds_report(context, request):
    rows = list(context["refunds"])
    report = Report("Báo cáo hoàn tiền hóa đơn", "hoan-tien-hoa-don.pdf", f"Tìm hóa đơn: {context['query'] or 'Tất cả'}", wide=True)
    completed = [row for row in rows if row.status == "COMPLETED"]
    report.note(f"Số phiếu: {len(rows)}; đã hoàn thực tế: {len(completed)}; tổng tiền đã hoàn: {money(sum(row.amount for row in completed))}.")
    report.note("Chỉ phiếu đã ghi nhận hoàn thực tế mới giảm dòng tiền và doanh thu. Hoàn tiền không tự hoàn nguyên liệu đã chế biến.")
    report.table("Toàn bộ phiếu hoàn phù hợp", ["Phiếu / hóa đơn", "Trạng thái", "Số tiền", "Phương thức", "Yêu cầu", "Hoàn thực tế", "Lý do / bằng chứng"],
                 [[f"HT{row.pk:06d}\n{row.invoice.invoice_code}", row.get_status_display(), money(row.amount), row.get_method_display(), f"{moment(row.requested_at)}\n{username(row.requested_by)}", f"{moment(row.completed_at)}\n{username(row.completed_by) if row.completed_by_id else '-'}", f"{row.reason}\n{row.reference}\n{row.completion_note}"] for row in rows], widths=(1.5, 1.5, 1.3, 1, 1.8, 1.8, 3), numeric=(2,))
    return report


def reconciliation_report(context, request):
    report = Report("Báo cáo đối soát ZaloPay", "doi-soat-zalopay.pdf", "Giao dịch đơn hàng cần đối soát hoặc đã có kết quả xử lý; tiền cọc được quản lý riêng.", wide=True)
    values = []
    for row in context["transactions"]:
        reconciliation = getattr(row, "reconciliation", None)
        values.append([row.app_trans_id, row.order_payment.order.order_code, money(row.amount), row.zp_trans_id,
                       moment(row.paid_at), reconciliation.get_outcome_display() if reconciliation else "Chờ đối soát",
                       f"{reconciliation.reference}\n{reconciliation.reason}\n{username(reconciliation.resolved_by)} - {moment(reconciliation.resolved_at)}" if reconciliation else row.last_error])
    report.table("Toàn bộ giao dịch đối soát", ["Mã giao dịch", "Đơn hàng", "Số tiền", "Mã ZaloPay", "Nhận tiền", "Kết quả", "Bằng chứng / nội dung"], values, widths=(1.7, 1.3, 1.2, 1.5, 1.7, 1.7, 3), numeric=(2,))
    return report


def invoices_report(context, request):
    rows = context["paginator"].object_list
    report = Report("Danh sách hóa đơn", "danh-sach-hoa-don.pdf",
                    f"Tìm kiếm: {context['query'] or 'Tất cả'}. Trạng thái: {dict(context['status_choices']).get(context['selected_status'], context['selected_status'] or 'Tất cả')}.", wide=True)
    report.table("Toàn bộ hóa đơn theo bộ lọc", ["Hóa đơn / đơn", "Bàn", "Khách hàng", "Trạng thái", "Chốt lúc", "Tổng tiền", "Đã hoàn", "Phương thức"],
                 [[f"{invoice.invoice_code}\n{invoice.order.order_code}", (invoice.order.table or (invoice.order.booking.table if invoice.order.booking else None)).code if invoice.order.table or invoice.order.booking else "-", invoice.customer.full_name if invoice.customer_id else "Khách vãng lai", invoice.get_status_display(), moment(invoice.closed_at), money(invoice.total), money(invoice.refunded_amount), ", ".join(dict.fromkeys(payment.get_method_display() for payment in invoice.payments.all()))] for invoice in rows], widths=(1.7, .7, 2, 1.3, 1.6, 1.3, 1.3, 1.3), numeric=(5, 6))
    report.note("Tổng tiền hóa đơn đã áp dụng giảm giá, trước hoàn; số đã hoàn hiển thị riêng. Danh sách gồm toàn bộ kết quả phù hợp, không giới hạn trang đang xem.")
    return report


def bill_report(context, request):
    order, invoice = context["order"], context.get("invoice")
    title = f"Hóa đơn thanh toán {invoice.invoice_code}" if invoice else f"Phiếu tạm tính {order.order_code}"
    report = Report(title, f"{'hoa-don-' + invoice.invoice_code if invoice else 'tam-tinh-' + order.order_code}.pdf")
    table = order.table or (order.booking.table if order.booking else None)
    customer = order.customer.full_name if order.customer_id else (order.booking.customer_name if order.booking else "Khách vãng lai")
    report.note(f"Mã đơn: {order.order_code}. Bàn: {table.code if table else '-'}. Khách hàng: {customer}.")
    if invoice:
        report.note(f"Thanh toán đủ: {moment(invoice.closed_at)}. Trạng thái: {invoice.get_status_display()}.")
    else:
        report.note("PHIẾU TẠM TÍNH - KHÔNG PHẢI HÓA ĐƠN. Số tiền có thể thay đổi trước khi thanh toán.")
    report.table("Chi tiết món", ["Món", "SL", "Đơn giá", "Thành tiền"],
                 [[f"{item.dish_name}\n{item.note}" if item.note else item.dish_name, number(item.quantity), money(item.unit_price), money(item.subtotal)] for item in order.items.all() if item.status != "CANCELLED"], widths=(3.5, .7, 1.4, 1.5), numeric=(1, 2, 3))
    if invoice:
        totals = [["Tiền món", money(invoice.subtotal)], ["Ưu đãi hạng khách", money(invoice.membership_discount_amount)], [f"Khuyến mãi {invoice.promotion_code}", money(invoice.promotion_discount_amount)], ["Tổng đã thanh toán", money(invoice.total)], ["Đã hoàn", money(invoice.refunded_amount)]]
        report.table("Thanh toán", ["Thời gian", "Phương thức", "Số tiền", "Thu ngân"],
                     [[moment(payment.created_at), payment.get_method_display(), money(payment.amount), payment.actor_snapshot] for payment in invoice.payments.all()], numeric=(2,))
    else:
        preview = context["preview"]
        totals = [["Tiền món", money(preview["subtotal"])], ["Ưu đãi hạng khách", money(preview["membership_discount"])], ["Khuyến mãi", money(preview["promotion_discount"])], ["Dự kiến thanh toán", money(preview["due"])]]
    report.table("Tổng hợp tiền", ["Khoản", "Giá trị"], totals, numeric=(1,))
    return report
