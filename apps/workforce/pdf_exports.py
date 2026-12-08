from core.pdf import Report, day, moment, number, username


def _scope(context):
    data = context["filters"].cleaned_data
    employee = data.get("employee")
    return f"Từ {day(data['start'])} đến {day(data['end'])}. Nhân viên: {employee.full_name if employee else 'Tất cả trong phạm vi được xem'}."


def schedules_report(context, request):
    personal = request.resolver_match.url_name == "mine"
    report = Report("Lịch và công của tôi" if personal else "Lịch làm việc nhân viên", "lich-va-cong-ca-nhan.pdf" if personal else "lich-lam-viec.pdf", _scope(context), wide=True)
    rows = context["rows"] if "rows" in context else context["page_obj"].paginator.object_list
    report.table("Lịch làm việc theo bộ lọc", ["Mã NV", "Nhân viên", "Ngày ca", "Ca", "Bắt đầu", "Kết thúc", "Trạng thái", "Ghi chú"],
                 [[row.employee.employee_code, row.employee.full_name, day(row.work_date), row.shift_name, moment(row.starts_at), moment(row.ends_at), row.get_status_display(), row.note] for row in rows], widths=(1, 2, 1.2, 1.3, 1.7, 1.7, 1.2, 2))
    if personal:
        attendance_rows = []
        for row in rows:
            attendance = getattr(row, "attendance", None)
            attendance_rows.append([day(row.work_date), row.shift_name,
                                    moment(attendance.checked_in_at) if attendance else "-",
                                    moment(attendance.checked_out_at) if attendance else "-",
                                    attendance.worked_minutes if attendance else 0,
                                    attendance.condition if attendance else "Chưa ghi nhận",
                                    attendance.get_review_display() if attendance else "Chưa có công"])
        report.table("Chấm công của tôi", ["Ngày ca", "Ca", "Vào thực tế", "Ra thực tế", "Phút công", "Tình trạng", "Duyệt"], attendance_rows, widths=(1.2, 1.3, 1.8, 1.8, 1, 1.7, 1), numeric=(4,))
        report.note("Phút công theo khung ca, trừ nghỉ cố định. Chỉ công đã duyệt được cộng vào bảng công tổng hợp.")
    return report


def timesheet_report(context, request):
    report = Report("Bảng công nhân viên", "bang-cong-nhan-vien.pdf", _scope(context), wide=True)
    report.note("Tổng giờ chỉ tính công đã duyệt, trong khung ca và trừ nghỉ cố định. Chưa tính tăng ca. Ca qua đêm tính vào ngày bắt đầu. Không gồm lịch đã hủy.")
    report.table("Tổng hợp theo nhân viên", ["Mã NV", "Họ tên", "Ca phân", "Đã duyệt", "Phút công", "Giờ công", "Lượt trễ", "Về sớm", "Vắng"],
                 [[row["employee"].employee_code, row["employee"].full_name, row["shifts"], row["approved"], row["minutes"], number(row["hours"], 2), row["late"], row["early"], row["absent"]] for row in context["summary"]], widths=(1, 2.7, .8, .8, 1, 1, .8, .8, .8), numeric=(2, 3, 4, 5, 6, 7, 8))
    details = []
    for row in context["page_obj"].paginator.object_list:
        attendance = getattr(row, "attendance", None)
        details.append([f"{row.employee.employee_code}\n{row.employee.full_name}", f"{day(row.work_date)}\n{row.shift_name}", f"{moment(row.starts_at)}\n{moment(row.ends_at)}", moment(attendance.checked_in_at) if attendance else "-", moment(attendance.checked_out_at) if attendance else "-", attendance.condition if attendance else "Chưa ghi nhận", attendance.get_review_display() if attendance else row.get_status_display()])
    report.table("Chi tiết toàn bộ ca theo bộ lọc", ["Nhân viên", "Ngày / ca", "Giờ phân", "Vào thực tế", "Ra thực tế", "Tình trạng", "Duyệt"], details, widths=(2, 1.5, 1.7, 1.7, 1.7, 1.5, 1))
    return report


def attendance_report(context, request):
    row, attendance = context["schedule"], context["attendance"]
    report = Report(f"Chi tiết công {row.employee.full_name}", f"chi-tiet-cong-{row.pk}.pdf")
    report.note(f"Mã nhân viên: {row.employee.employee_code}. Ca: {row.shift_name}. Ngày ca: {day(row.work_date)}.")
    report.table("Thông tin ca và chấm công", ["Nội dung", "Giá trị"], [
        ["Bắt đầu ca", moment(row.starts_at)], ["Kết thúc ca", moment(row.ends_at)],
        ["Vào thực tế", moment(attendance.checked_in_at) if attendance else "-"],
        ["Ra thực tế", moment(attendance.checked_out_at) if attendance else "-"],
        ["Tình trạng", attendance.condition if attendance else "Chưa ghi nhận"],
        ["Duyệt", attendance.get_review_display() if attendance else row.get_status_display()],
        ["Phút công tính được", attendance.worked_minutes if attendance else 0],
        ["Người duyệt", username(attendance.approved_by) if attendance and attendance.approved_by_id else "-"],
        ["Duyệt lúc", moment(attendance.approved_at) if attendance else "-"],
        ["Lý do điều chỉnh", attendance.note if attendance else "-"],
    ])
    report.note("Chỉ công đã duyệt được cộng vào tổng giờ của bảng công. PDF chỉ phản ánh dữ liệu đã lưu, không lưu thay đổi trên biểu mẫu.")
    report.table("Nhật ký chấm công", ["Thời gian", "Thao tác", "Nội dung"], [[moment(log.created_at), log.action, log.description] for log in context["logs"]], widths=(1.5, 1.5, 3))
    return report
