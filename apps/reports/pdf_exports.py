"""Report content shared with the operational views and their published AI snapshots."""
from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.utils import timezone

from core.pdf import Report, day, money, moment, number, percentage


def add_forecast(report, forecast, *, chart=True):
    report.note("Kỳ dự báo độc lập với khoảng ngày của báo cáo vận hành.")
    if forecast.get("is_demo"):
        report.note("DỮ LIỆU MÔ PHỎNG. Kết quả dùng trình diễn, chưa chứng minh hiệu quả trên bán hàng thực tế.")
    elif forecast.get("is_bootstrap"):
        report.note("Nguồn: lịch sử ban đầu do người dùng cung cấp, kết hợp đơn hoàn tất từ hệ thống. Sai số có thể gồm lịch sử ban đầu, chưa phản ánh riêng chất lượng trên đơn thật mới.")
        origins = forecast.get("history_origins") or {}
        if origins:
            report.note(f"Lịch sử ban đầu: {origins.get('seed_days', 0)} ngày; từ hệ thống: {origins.get('application_days', 0)} ngày.")
    else:
        report.note("Nguồn: dữ liệu xuất từ ứng dụng; cần xác nhận nguồn kinh doanh trước khi kết luận hiệu quả thực tế.")
    if not forecast.get("ready"):
        report.note("Chưa có kết quả dự báo hợp lệ để hiển thị.")
        return
    report.note(f"Dữ liệu học đến {day(forecast['trained_until'])}. Kỳ dự báo: {day(forecast['date_from'])} - {day(forecast['date_to'])}.")
    if forecast.get("is_stale"):
        report.note("Kỳ dự báo chưa được cập nhật cho hôm nay. Đang sử dụng bộ kết quả đã công bố trước đó.")
    if forecast.get("last_update_failed"):
        report.note("Lần cập nhật gần nhất thất bại; hệ thống giữ bộ dự báo thành công trước đó.")
    rows = forecast["rows"]
    if chart:
        report.chart("Số đơn dự kiến theo ngày", [day(row["day"]) for row in rows], [row["orders"] for row in rows])
    report.table("Dự báo số đơn", ["Ngày", "Số đơn dự kiến"],
                 [[day(row["day"]), number(row["orders"], 0)] for row in rows]
                 + [["Tổng kỳ", number(sum(row["orders"] for row in rows), 0)]], numeric=(1,))
    report.table("Sai số trên 28 ngày kiểm tra", ["Phương pháp", "MAE (đơn/ngày)"], [
        ["Random Forest", number(forecast["mae"])], ["Cùng thứ tuần trước", number(forecast["baseline_mae"])]], numeric=(1,))
    report.note(f"Mã lần chạy: {forecast['run_id']}. Công bố: {moment(forecast['published_at'])}.")


def forecast_report(context, request):
    report = Report("Dự báo số đơn trong 7 ngày", "du-bao-so-don.pdf")
    add_forecast(report, context["order_forecast"])
    return report


def operational_report(context, request):
    start, end = context["date_from"], context["date_to"]
    report = Report("Báo cáo vận hành nhà hàng", f"bao-cao-{start:%Y%m%d}-{end:%Y%m%d}.pdf",
                    f"Từ {day(start)} đến {day(end)} (giờ Việt Nam)", wide=True)
    report.table("Chỉ tiêu tổng hợp", ["Chỉ tiêu", "Giá trị", "Cách ghi nhận"], [
        ["Doanh thu sau hoàn", money(context["revenue"]), "Hóa đơn chốt trong kỳ, trừ hoàn tiền được ghi nhận trong kỳ"],
        ["Hóa đơn chốt trước hoàn", money(context["gross_revenue"]), f"{context['invoice_count']} hóa đơn đã thanh toán"],
        ["Hoàn hóa đơn", money(context["invoice_refunded"]), "Khoản hoàn đã hoàn tất trong kỳ"],
        ["Tiền thực thu", money(context["collected"]), "Phiếu thu, cọc, hoàn và khoản đối soát theo thời điểm ghi nhận"],
        ["Giá vốn món đã bán", money(context["cost_of_goods"]), "Giá vốn đã lưu của món thuộc hóa đơn chốt trong kỳ"],
        ["Lãi gộp", money(context["gross_profit"]), "Doanh thu sau hoàn trừ giá vốn; chưa trừ chi phí vận hành"],
        ["Biên lãi gộp", f"{number(context['gross_margin'], 1)}%", "Lãi gộp / doanh thu sau hoàn"],
        ["Nhập hàng", money(context["purchase_cost"]), "Phiếu đã nhận hàng trong kỳ"],
        ["Hao hụt", money(context["waste_cost"]), "Hao hụt đã ghi nhận, thiếu qua kiểm kê và món đặt trước đã tiêu hao khi hủy"],
        ["Giá trị hóa đơn trung bình", money(context["average_bill"]), "Trung bình hóa đơn chốt trong kỳ, trước hoàn"],
        ["Đang chờ thu", money(context["outstanding"]["total"]), f"{context['outstanding']['count']} hóa đơn chưa thu đủ tại thời điểm xuất"],
        ["Khách hàng mới", context["new_customers"], "Hồ sơ tạo trong kỳ"],
    ], widths=(2, 1.4, 4), numeric=(1,))
    report.table("Dòng tiền và tiền cọc", ["Khoản", "Giá trị"], [
        ["Thu hóa đơn trong kỳ", money(context["settlement_collected"])],
        ["Cọc đã nhận", money(context["deposit_collected"])], ["Cọc đã hoàn", money(context["deposit_refunded"])],
        ["Khoản ZaloPay nhận cần đối soát", money(context["review_received"])],
        ["Khoản đối soát đã hoàn", money(context["review_refunded"])],
    ], numeric=(1,))
    report.note("Khấu trừ cọc không được cộng vào tiền thu lần nữa. Biểu đồ ngày và bảng món giữ doanh số trước hoàn; cơ cấu phương thức chỉ tính phiếu thu hóa đơn trước hoàn.")
    daily = context["revenue_by_day"]
    if len(daily) <= 31:
        report.chart("Doanh số hóa đơn theo ngày (trước hoàn)", [day(row["day"]) for row in daily], [row["total"] for row in daily], formatter=money)
    report.table("Doanh số hóa đơn theo ngày (trước hoàn)", ["Ngày", "Số hóa đơn", "Doanh số"],
                 [[day(row["day"]), row["invoice_count"], money(row["total"])] for row in daily], numeric=(1, 2))
    report.table("Phương thức thu hóa đơn (trước hoàn)", ["Phương thức", "Lượt thu", "Số tiền", "Tỷ trọng"],
                 [[row["label"], row["payment_count"], money(row["total"]), f"{number(row['percent'], 2)}%"] for row in context["payment_methods"]], numeric=(1, 2, 3))
    booking = context["booking_summary"]
    report.table("Tình hình phục vụ", ["Lượt đặt / tiếp nhận", "Khách dự kiến", "Đã tiếp nhận", "Hoàn tất", "Hủy / không đến", "Khách trực tiếp"],
                 [[booking[key] for key in ("total", "guests", "served", "completed", "cancelled", "walk_ins")]], numeric=tuple(range(6)))
    report.table("10 món bán chạy", ["Món / đơn vị", "Số lượng", "Số đơn", "Doanh số", "Giá vốn", "Lãi gộp"],
                 [[f"{row['dish_name']} ({row['dish_code']})\n{row['unit_name']}", number(row["sold_quantity"]), row["order_count"], money(row["revenue"]), money(row["cost"]), money(row["profit"])] for row in context["top_dishes"]], widths=(3, 1, 1, 1.5, 1.5, 1.5), numeric=(1, 2, 3, 4, 5))
    report.note("Doanh số theo món = đơn giá x số lượng; chưa phân bổ giảm giá hóa đơn và khoản hoàn xuống từng món. Danh sách chỉ gồm 10 món đứng đầu.")
    report.table("10 bàn tạo doanh số cao nhất (trước hoàn)", ["Bàn", "Khu vực", "Số hóa đơn", "Doanh số"],
                 [[row["order__table__code"], row["order__table__area__name"], row["invoice_count"], money(row["revenue"])] for row in context["top_tables"]], numeric=(2, 3))
    from .selectors import revenue_ledger_rows
    from .views import _period_bounds
    ledger = list(revenue_ledger_rows(*_period_bounds(start, end)))
    report.table("Chi tiết toàn bộ hóa đơn và khoản hoàn trong kỳ", ["Hóa đơn / đơn", "Bàn / khu vực", "Ghi nhận", "Doanh thu", "Giá vốn", "Lãi gộp", "Phương thức / bút toán"],
                 [[f"{r[0]}\n{r[2]}", f"{r[3]}\n{r[4]}", r[6], money(r[7]), money(r[8]), money(r[9]), f"{r[10]}\n{r[11]}"] for r in ledger], widths=(1.8, 1.2, 1.5, 1.5, 1.5, 1.5, 2), numeric=(3, 4, 5))
    report.note(f"Tổng doanh thu chi tiết: {money(sum(row[7] for row in ledger))}. Các khoản hoàn là bút toán âm theo ngày hoàn, kể cả hóa đơn chốt ở kỳ trước.")
    add_forecast(report, context["order_forecast"], chart=False)
    return report


def quality_report(context, request):
    quality, model = context["quality"], context["model"]
    provenance = model.get("data_provenance")
    provenance_label = provenance.get("kind", "Chưa xác nhận") if isinstance(provenance, dict) else (provenance or "Chưa xác nhận")
    evaluation = model.get("evaluation") if isinstance(model.get("evaluation"), dict) else {}
    training = model.get("training") if isinstance(model.get("training"), dict) else {}
    report = Report("Chất lượng gợi ý món bằng Apriori", "chat-luong-goi-y-ai.pdf")
    enabled = context["quality_gate_enabled"]
    strategy = "Apriori đã qua điều kiện công bố" if quality["passed"] else "Món phổ biến từ hóa đơn đã thanh toán trong 90 ngày gần nhất"
    report.note(f"Cách gợi ý đang áp dụng: {strategy}." if enabled else "Cổng kiểm tra chất lượng đang tắt; gợi ý sử dụng mô hình đã cấu hình.")
    report.table("Nguồn dữ liệu và đánh giá", ["Chỉ tiêu", "Giá trị"], [
        ["Nguồn mô hình", model.get("data_source", "Chưa có mô hình hợp lệ")],
        ["Phân loại dữ liệu", provenance_label],
        ["Lượt khách đã thanh toán chưa hoàn", context["paid_visit_count"]], ["Ngày có hóa đơn", context["observed_days"]],
        ["Giỏ huấn luyện", quality["train_baskets"]], ["Ngưỡng giỏ huấn luyện", quality["min_train"]],
        ["Giỏ kiểm tra đủ điều kiện", quality["eligible_baskets"]], ["Ngưỡng giỏ kiểm tra", quality["min_eligible"]],
        ["Hit Rate@3 Apriori", percentage(quality["hit_rate_at_k"])],
        ["Hit Rate@3 món phổ biến", percentage(quality["baseline_hit_rate_at_k"])],
        ["Tỷ lệ giỏ nhận được gợi ý", percentage(evaluation.get("recommendation_coverage"))],
        ["Số luật", training.get("rule_count", 0)],
    ])
    for reason in quality["reasons"]:
        report.note(f"Điều kiện chưa đạt: {reason}")
    report.note(quality["note"])
    report.note("Số lượt và ngày có hóa đơn là số liệu sơ bộ; bộ xuất giỏ còn kiểm tra đầy đủ nhóm đơn tách. Dữ liệu xuất từ ứng dụng chưa tự chứng minh đó là giao dịch kinh doanh thực.")
    catalog = {item["dish_id"]: item["dish_name"] for item in model.get("catalog", [])}
    report.table("Luật kết hợp của mô hình hiện tại", ["Điều kiện", "Gợi ý", "Support", "Confidence", "Lift"],
                 [[", ".join(catalog.get(x, x) for x in rule["antecedents"]), ", ".join(catalog.get(x, x) for x in rule["consequents"]), number(rule["support"], 4), number(rule["confidence"], 4), number(rule["lift"], 4)] for rule in model.get("rules", [])], widths=(3, 2, 1.2, 1.2, 1.2), numeric=(2, 3, 4))
    return report


def transactions_report(context, request):
    from apps.orders.ai_export import transaction_rows
    report = Report("Giỏ món đã thanh toán phục vụ phân tích AI", "du-lieu-gio-mon-ai.pdf", wide=True)
    report.note("Nguồn: application_export. Không chứa tên, số điện thoại hoặc tài khoản khách. Chỉ xuất lượt ăn đã thanh toán đủ cả nhóm tách; chỉ gồm món đã phục vụ.")
    report.table("Dữ liệu giao dịch", ["Mã giỏ", "Thời điểm đóng", "Mã món", "Tên món", "Số lượng"],
                 [[row["basket_id"], row["basket_closed_at"], row["dish_code"], row["dish_name"], row["quantity"]] for row in transaction_rows(end_at=timezone.now())], widths=(1.5, 2.5, 1, 3, 1), numeric=(4,))
    return report


def dashboard_report(context, request):
    if "dashboard" not in context:
        raise PermissionDenied("Bạn không có quyền xuất báo cáo tổng quan.")
    data = context["dashboard"]
    start = data["today"] - timedelta(days=data["days"] - 1)
    report = Report("Tổng quan hoạt động nhà hàng", "tong-quan-van-hanh.pdf",
                    f"Chuỗi doanh thu: {day(start)} - {day(data['today'])}. Các chỉ tiêu hôm nay và dữ liệu 30 ngày được ghi riêng.")
    metrics = [["Doanh thu hôm nay (sau hoàn)", money(data["revenue"])]]
    for key, label in (("order_count", "Đơn tạo hôm nay"), ("booking_count", "Lịch đặt hôm nay"), ("occupied_count", "Bàn đang phục vụ"), ("table_count", "Bàn đang hoạt động")):
        if data.get(key) is not None:
            metrics.append([label, data[key]])
    report.table("Chỉ tiêu hôm nay", ["Chỉ tiêu", "Giá trị"], metrics)
    chart = data["chart"]
    report.chart("Doanh thu theo ngày (sau hoàn)", chart["labels"], chart["revenue"], formatter=money)
    headers = ["Ngày", "Doanh thu sau hoàn"] + (["Đơn tạo trong ngày"] if chart["show_orders"] else [])
    report.table("Số liệu theo ngày", headers, [[day(start + timedelta(days=i)), money(value)] + ([chart["orders"][i]] if chart["show_orders"] else []) for i, value in enumerate(chart["revenue"])], numeric=tuple(range(1, len(headers))))
    if data["distribution"]:
        report.table("Trạng thái đơn tạo hôm nay", ["Trạng thái", "Số đơn"], [[row["label"], row["count"]] for row in data["distribution"]], numeric=(1,))
    if "upcoming_bookings" in data:
        report.table("Lịch đặt sắp tới (tối đa 4)", ["Giờ đến", "Khách hàng", "Bàn", "Số khách"],
                     [[moment(row.starts_at), row.customer.full_name if row.customer_id else row.customer_name, row.table.code, row.party_size] for row in data["upcoming_bookings"]], numeric=(3,))
    report.table("5 món bán nhiều nhất trong 30 ngày", ["Món", "Số lượng", "Đơn vị"], [[row["dish_name"], number(row["quantity"]), row["unit_name"]] for row in data["top_dishes"]], numeric=(1,))
    if "top_ingredients" in data:
        report.table("5 nguyên liệu sử dụng nhiều nhất theo giá trị trong 30 ngày", ["Nguyên liệu", "Lượng sử dụng ròng", "Đơn vị", "Giá trị"], [[row["ingredient__name"], number(row["used"]), row["ingredient__unit"], money(row["value"])] for row in data["top_ingredients"]], numeric=(1, 3))
        report.table("Nguyên liệu cần bổ sung hiện tại (tối đa 5)", ["Mã", "Nguyên liệu", "Tồn", "Đơn vị"], [[row.code, row.name, number(row.stock_quantity), row.unit] for row in data["low_stock"]], numeric=(2,))
    if data["recent_orders"]:
        report.table("Đơn hàng hôm nay gần nhất (tối đa 5)", ["Mã đơn", "Khách hàng", "Bàn", "Tổng tiền", "Trạng thái", "Giờ tạo"],
                     [[row.order_code, row.customer.full_name if row.customer_id else "Khách tại quán", row.table.code if row.table_id else (row.booking.table.code if row.booking_id else "-"), money(row.total), row.get_status_display(), moment(row.created_at)] for row in data["recent_orders"]], widths=(1.2, 1.5, .6, 1.3, 1.2, 1.5), numeric=(3,))
    if data["recent_logs"]:
        report.table("Hoạt động gần đây (tối đa 5)", ["Thời gian", "Đơn", "Thao tác", "Người thực hiện"],
                     [[moment(row.created_at), row.order.order_code, row.action, row.actor_snapshot] for row in data["recent_logs"]], widths=(1.5, 1, 2, 1.5))
    add_forecast(report, context["order_forecast"])
    return report
