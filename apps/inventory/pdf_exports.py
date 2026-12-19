from core.pdf import Report, day, money, moment, number, username


def inventory_report(context, request):
    filters = context["filter_form"].cleaned_data
    scope = f"Tồn tại thời điểm xuất. Tìm kiếm: {filters.get('q') or 'Tất cả'}; chỉ sắp hết / hết: {'Có' if filters.get('low_stock') else 'Không'}."
    report = Report("Báo cáo tồn kho nguyên liệu", "ton-kho-nguyen-lieu.pdf", scope, wide=True)
    report.table("Tổng quan toàn kho", ["Nguyên liệu", "Sắp hết / hết", "Món thiếu công thức", "Món không đủ tồn"],
                 [[context[key] for key in ("ingredient_count", "low_stock_count", "missing_recipe_count", "unavailable_dish_count")]])
    report.note("Các chỉ tiêu tổng quan tính trên toàn kho; danh sách nguyên liệu bên dưới áp dụng bộ lọc.")
    report.table("Nguyên liệu theo bộ lọc", ["Mã", "Nguyên liệu", "Đơn vị", "Tồn", "Giá vốn BQ / đơn vị", "Giá trị tồn", "Ngưỡng", "Trạng thái"],
                 [[row.code, row.name, row.unit, number(row.stock_quantity), money(row.average_unit_cost), money(row.stock_quantity * row.average_unit_cost), number(row.low_stock_threshold), "Ngừng dùng" if not row.is_active else ("Sắp hết" if row.is_low_stock else "Ổn định")] for row in context["ingredients"]], widths=(1, 2.5, .8, 1, 1.3, 1.4, 1, 1), numeric=(3, 4, 5, 6))
    report.table("Khả năng phục vụ món theo định mức hiện tại", ["Mã món", "Món", "Số nguyên liệu", "Số phần có thể làm", "Theo dõi kho"],
                 [[dish.code, dish.name, dish.recipe_line_count, dish.inventory_portions, "Có" if dish.tracks_inventory else "Không"] for dish in context["recipe_dishes"]], widths=(1, 3, 1, 1.5, 1), numeric=(2, 3))
    report.note("Số phần có thể làm chỉ dựa trên tồn và định mức hiện tại; không phải dự báo nhu cầu.")
    return report


def usage_report(context, request):
    report = Report("Báo cáo sử dụng nguyên liệu trong ngày", f"su-dung-nguyen-lieu-{context['usage_day']:%Y%m%d}.pdf", f"Ngày {day(context['usage_day'])} (giờ Việt Nam)", wide=True)
    report.note(f"Nguyên liệu đã xuất: {context['used_ingredient_count']}. Giao dịch trong ngày: {context['usage_transaction_count']}.")
    report.note("Sử dụng ròng = xuất theo món + xuất thủ công - hoàn do hủy món. Hao hụt gồm ghi nhận riêng và thiếu qua kiểm kê, không tính phần thừa. Hoàn lượng xuất từ ngày trước có thể làm số ròng hôm nay âm.")
    report.table("Tổng hợp theo nguyên liệu", ["Nguyên liệu", "Đơn vị", "Theo món", "Xuất thủ công", "Hoàn kho", "Sử dụng ròng", "Hao hụt"],
                 [[f"{row['ingredient__code']} - {row['ingredient__name']}", row["ingredient__unit"]] + [number(row[key]) for key in ("sale_quantity", "export_quantity", "return_quantity", "used_quantity", "waste_quantity")] for row in context["usage_rows"]], widths=(3, 1, 1, 1, 1, 1, 1), numeric=(2, 3, 4, 5, 6))
    report.table("Toàn bộ giao dịch trong ngày", ["Thời gian", "Nguyên liệu", "Loại", "Số lượng", "Ghi chú", "Người ghi"],
                 [[moment(row.created_at), row.ingredient.name, row.get_transaction_type_display(), f"{number(row.quantity)} {row.ingredient.unit}", row.note, username(row.performed_by)] for row in context["page_obj"].paginator.object_list], widths=(1.6, 2, 1.5, 1, 3, 1))
    return report


def purchases_report(context, request):
    report = Report("Danh sách phiếu nhập hàng", "phieu-nhap-hang.pdf", "Toàn bộ phiếu nhập, gồm nháp, đã nhận và đã hủy.", wide=True)
    report.note("Tồn kho chỉ tăng khi phiếu đã xác nhận nhận hàng.")
    report.table("Phiếu nhập hàng", ["Mã phiếu", "Ngày tạo", "Nhà cung cấp", "Chứng từ", "Trạng thái", "Ngày nhận", "Tổng giá trị"],
                 [[row.receipt_code, moment(row.created_at), row.supplier.name, row.invoice_number, row.get_status_display(), moment(row.received_at), money(row.total)] for row in context["receipts"]], widths=(1, 1.6, 2, 1.5, 1.3, 1.6, 1.5), numeric=(6,))
    return report


def purchase_report(context, request):
    receipt = context["receipt"]
    report = Report(f"Phiếu nhập hàng {receipt.receipt_code}", f"phieu-nhap-{receipt.receipt_code}.pdf")
    report.note(f"Trạng thái: {receipt.get_status_display()}. Nhà cung cấp: {receipt.supplier.name}. Chứng từ: {receipt.invoice_number or '-'}.")
    report.note(f"Tạo: {moment(receipt.created_at)} - {username(receipt.created_by)}. Nhận hàng: {moment(receipt.received_at)} - {username(receipt.confirmed_by)}.")
    if receipt.status != "RECEIVED":
        report.note("Phiếu này chưa xác nhận nhận hàng; không phải minh chứng đã tăng tồn kho.")
    report.table("Chi tiết nguyên liệu", ["Mã / nguyên liệu", "Số lượng", "Đơn vị", "Đơn giá", "Thành tiền"],
                 [[f"{line.ingredient.code}\n{line.ingredient.name}", number(line.quantity), line.ingredient.unit, money(line.unit_cost), money(line.subtotal)] for line in receipt.lines.all()], widths=(3, 1, .8, 1.5, 1.5), numeric=(1, 3, 4))
    report.note(f"Tổng giá trị: {money(receipt.total)}. Ghi chú: {receipt.note or '-'}")
    return report


def stocktakes_report(context, request):
    report = Report("Danh sách phiếu kiểm kê", "danh-sach-kiem-ke.pdf", wide=True)
    report.table("Toàn bộ phiếu kiểm kê", ["Mã", "Trạng thái", "Ngày tạo", "Người tạo", "Ngày chốt", "Người chốt", "Ghi chú"],
                 [[row.stocktake_code, row.get_status_display(), moment(row.created_at), username(row.created_by), moment(row.posted_at), username(row.posted_by), row.note] for row in context["stocktakes"]], widths=(1, 1, 1.6, 1, 1.6, 1, 2))
    return report


def stocktake_report(context, request):
    stocktake = context["stocktake"]
    report = Report(f"Phiếu kiểm kê {stocktake.stocktake_code}", f"kiem-ke-{stocktake.stocktake_code}.pdf")
    report.note(f"Trạng thái: {stocktake.get_status_display()}. Tạo: {moment(stocktake.created_at)} - {username(stocktake.created_by)}. Chốt: {moment(stocktake.posted_at)} - {username(stocktake.posted_by)}.")
    if stocktake.status == "DRAFT":
        report.note("Phiếu đang kiểm; chỉ xuất số liệu đã lưu. Dữ liệu chưa lưu trong biểu mẫu không được ghi vào PDF. Tồn hệ thống trên phiếu được xác định khi chốt kiểm kê.")
    report.table("Chi tiết kiểm kê", ["Nguyên liệu", "Đơn vị", "Tồn hệ thống khi chốt", "Tồn thực tế đã lưu", "Chênh lệch"],
                 [[f"{line.ingredient.code}\n{line.ingredient.name}", line.ingredient.unit, number(line.system_quantity) if stocktake.status == "POSTED" else "Chưa chốt", number(line.actual_quantity), number(line.difference) if stocktake.status == "POSTED" else "Chưa chốt"] for line in stocktake.lines.all()], widths=(3, .8, 1.4, 1.4, 1.2), numeric=(2, 3, 4))
    report.note(f"Ghi chú: {stocktake.note or '-'}")
    return report


def waste_report(context, request):
    rows = list(context["records"])
    report = Report("Báo cáo hao hụt và hư hỏng", "hao-hut-kho.pdf", "Gồm hao hụt ghi nhận riêng và phần thiếu khi chốt kiểm kê; không tính phần thừa.", wide=True)
    report.note("Thiếu qua kiểm kê được tổng hợp từ giao dịch đã cập nhật tồn, không trừ kho lần nữa. Giá trị theo đơn giá vốn đã lưu khi chốt.")
    report.note(f"Tổng giá trị hao hụt: {money(sum(row.total_cost for row in rows))}.")
    report.table("Chi tiết hao hụt", ["Mã / thời gian", "Nguyên liệu", "Nguyên nhân", "Số lượng", "Giá trị", "Ghi chú", "Người ghi"],
                 [[f"{row.waste_code}\n{moment(row.created_at)}", row.ingredient.name, row.get_reason_display(), f"{number(row.quantity)} {row.ingredient.unit}", money(row.total_cost), row.note, username(row.recorded_by)] for row in rows], widths=(1.7, 2, 1, 1, 1.3, 2, 1), numeric=(3, 4))
    return report


def recipe_report(context, request):
    dish = context["dish"]
    report = Report(f"Định mức và giá vốn món {dish.name}", f"dinh-muc-{dish.code}.pdf")
    report.note(f"Mã món: {dish.code}. Giá bán: {money(dish.price)}. Giá vốn ước tính: {money(context['estimated_cost'])}. Số phần có thể làm: {context['producible_portions']}.")
    report.table("Định mức cho một phần", ["Nguyên liệu", "Định lượng", "Đơn vị", "Giá vốn BQ / đơn vị", "Chi phí ước tính"],
                 [[line.ingredient.name, number(line.quantity), line.ingredient.unit, money(line.ingredient.average_unit_cost), money(line.estimated_cost)] for line in context["recipe_lines"]], widths=(2.5, 1, .8, 1.5, 1.5), numeric=(1, 3, 4))
    report.note("Chi phí ước tính theo định mức và giá vốn bình quân hiện tại; không thay thế giá vốn đã lưu của các giao dịch cũ.")
    return report
