"""Serialize workforce writes with the existing HR lock; re-read every actor/device."""
from core.db_locks import transaction_lock
from datetime import datetime, timedelta
import hashlib
import secrets
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction, models
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.employees.models import EmployeeProfile, EmploymentStatus
from core.permissions import can_manage_accounts
from .models import Attendance, AttendanceLog, FaceChallenge, FaceProfile, KioskDevice, WorkSchedule, WorkShift

COOKIE_NAME = "qlnh_attendance_device"


def workforce_lock():
    transaction_lock(81723001)


def manager(actor):
    workforce_lock()
    current = get_user_model().objects.filter(pk=getattr(actor, "pk", None)).first()
    if not can_manage_accounts(current):
        raise PermissionDenied("Chỉ quản lý được thực hiện thao tác này.")
    return current


def employee_ready(employee_id):
    employee = EmployeeProfile.objects.select_related("user", "job_position").get(pk=employee_id)
    if employee.employment_status != EmploymentStatus.WORKING or not employee.user.is_active or not employee.job_position.is_active:
        raise ValidationError("Hồ sơ nhân viên hoặc vị trí công việc đã ngừng hoạt động; không thể phân ca hay chấm công.")
    return employee


def log(action, description, *, actor=None, schedule=None, device=None):
    AttendanceLog.objects.create(action=action, description=description, actor=actor, schedule=schedule, device=device)


@transaction.atomic
def save_shift(*, actor, data, shift_id=None):
    actor = manager(actor)
    shift = WorkShift.objects.get(pk=shift_id) if shift_id else WorkShift()
    for field in ("code", "name", "starts_at", "ends_at", "break_minutes", "grace_minutes", "is_active"):
        setattr(shift, field, data[field])
    shift.code = shift.code.strip().upper()
    shift.full_clean()
    shift.save()
    log("SHIFT_SAVE", f"Lưu ca {shift.code}: {shift.name}.", actor=actor)
    return shift


@transaction.atomic
def assign_schedule(*, actor, employee_id, shift_id, work_date, note=""):
    actor = manager(actor)
    employee = employee_ready(employee_id)
    shift = WorkShift.objects.get(pk=shift_id)
    if not shift.is_active:
        raise ValidationError("Ca làm này đã ngừng sử dụng. Hãy chọn một ca đang hoạt động.")
    if work_date < timezone.localdate() or work_date < employee.join_date:
        raise ValidationError("Ngày phân ca phải từ hôm nay trở đi và không trước ngày nhân viên bắt đầu làm việc.")
    start = timezone.make_aware(datetime.combine(work_date, shift.starts_at))
    end = timezone.make_aware(datetime.combine(work_date, shift.ends_at))
    if end <= start:
        end += timedelta(days=1)
    if WorkSchedule.objects.filter(employee=employee, starts_at__lt=end, ends_at__gt=start).exclude(status=WorkSchedule.Status.CANCELLED).exists():
        raise ValidationError("Nhân viên đã có lịch ca trùng thời gian này, kể cả lịch nháp hoặc ca qua đêm. Hãy chọn khung giờ khác.")
    schedule = WorkSchedule(employee=employee, shift=shift, work_date=work_date, starts_at=start, ends_at=end,
                            shift_name=shift.name, break_minutes=shift.break_minutes, grace_minutes=shift.grace_minutes,
                            note=note.strip(), created_by=actor)
    schedule.full_clean()
    schedule.save()
    log("ASSIGN", f"Phân ca {shift.name} cho {employee.employee_code} ngày {work_date}.", actor=actor, schedule=schedule)
    return schedule


@transaction.atomic
def change_schedule(*, actor, schedule_id, revision, action):
    actor = manager(actor)
    schedule = WorkSchedule.objects.select_for_update().get(pk=schedule_id)
    if schedule.revision != revision:
        raise ValidationError("Lịch ca vừa được người khác cập nhật. Hãy tải lại trang rồi thử lại.")
    if Attendance.objects.filter(schedule=schedule).exists():
        raise ValidationError("Ca này đã có bản ghi chấm công nên không thể sửa hoặc hủy lịch. Hãy xử lý tại Bảng công.")
    if action == "publish" and schedule.status == WorkSchedule.Status.DRAFT:
        employee_ready(schedule.employee_id)
        if schedule.ends_at <= timezone.now():
            raise ValidationError("Ca đã kết thúc nên không thể công bố. Hãy tạo lịch cho một ca sắp diễn ra.")
        schedule.status = WorkSchedule.Status.PUBLISHED
    elif action == "cancel" and schedule.status != WorkSchedule.Status.CANCELLED:
        schedule.status = WorkSchedule.Status.CANCELLED
    else:
        raise ValidationError("Không thể thực hiện thao tác này với trạng thái hiện tại của ca. Hãy tải lại lịch để kiểm tra.")
    schedule.revision += 1
    schedule.save(update_fields=("status", "revision"))
    log("SCHEDULE_STATE", schedule.get_status_display(), actor=actor, schedule=schedule)


def validate_times(schedule, checked_in, checked_out):
    if checked_out and (not checked_in or checked_out <= checked_in):
        raise ValidationError("Giờ ra phải sau giờ vào. Hãy kiểm tra lại cả hai mốc thời gian.")
    now = timezone.now()
    for value in (checked_in, checked_out):
        if value and (timezone.is_naive(value) or value > now or value < schedule.starts_at - timedelta(hours=1) or value > schedule.ends_at + timedelta(hours=4)):
            raise ValidationError("Giờ công phải từ 1 giờ trước khi ca bắt đầu đến tối đa 4 giờ sau khi ca kết thúc, và không được ở tương lai.")


@transaction.atomic
def review_attendance(*, actor, schedule_id, revision, action, checked_in=None, checked_out=None, reason=""):
    actor = manager(actor)
    schedule = WorkSchedule.objects.select_for_update().get(pk=schedule_id)
    if schedule.status != WorkSchedule.Status.PUBLISHED:
        raise ValidationError("Chỉ có thể xử lý bảng công của ca đã công bố.")
    attendance = Attendance.objects.filter(schedule=schedule).first()
    if (attendance.revision if attendance else 0) != revision:
        raise ValidationError("Bảng công vừa được cập nhật. Hãy tải lại trang để xem dữ liệu mới rồi thử lại.")
    if schedule.employee.user_id == actor.pk:
        raise PermissionDenied("Công của chính mình cần một quản lý khác xử lý.")
    if action == "reopen":
        if not attendance or attendance.review != Attendance.Review.APPROVED or not reason.strip():
            raise ValidationError("Chỉ có thể mở lại bản công đã duyệt. Hãy nhập lý do điều chỉnh.")
        attendance.review = Attendance.Review.PENDING
        attendance.approved_by = None
        attendance.approved_at = None
    elif action == "correct":
        if attendance and attendance.review == Attendance.Review.APPROVED:
            raise ValidationError("Bản công đã được duyệt. Hãy mở lại bản công trước khi điều chỉnh.")
        if not reason.strip():
            raise ValidationError("Hãy nhập lý do trước khi điều chỉnh giờ công hoặc ghi nhận vắng.")
        if not checked_in and schedule.ends_at > timezone.now():
            raise ValidationError("Chỉ có thể ghi nhận vắng sau khi ca làm đã kết thúc.")
        validate_times(schedule, checked_in, checked_out)
        attendance = attendance or Attendance(schedule=schedule, revision=0)
        attendance.checked_in_at, attendance.checked_out_at = checked_in, checked_out
        attendance.note = reason.strip()
    elif action == "approve":
        if not attendance or attendance.review == Attendance.Review.APPROVED:
            raise ValidationError("Không có bản công chờ duyệt cho ca này, hoặc bản công đã được duyệt.")
        if schedule.ends_at > timezone.now():
            raise ValidationError("Chỉ có thể duyệt công sau khi ca làm đã kết thúc.")
        if attendance.checked_in_at and not attendance.checked_out_at:
            raise ValidationError("Bản công còn thiếu giờ ra. Hãy bổ sung hoặc điều chỉnh giờ ra trước khi duyệt.")
        if not attendance.checked_in_at and not attendance.note:
            raise ValidationError("Bản công vắng cần có lý do. Hãy điều chỉnh và ghi rõ lý do trước khi duyệt.")
        attendance.review = Attendance.Review.APPROVED
        attendance.approved_by = actor
        attendance.approved_at = timezone.now()
    else:
        raise ValidationError("Thao tác xử lý công không hợp lệ. Hãy tải lại trang và thử lại.")
    before = Attendance.objects.filter(pk=attendance.pk).values("checked_in_at", "checked_out_at", "review").first()
    attendance.revision += 1
    attendance.full_clean()
    attendance.save()
    log("ATTENDANCE_" + action.upper(), f"Trước: {before}; sau: vào={attendance.checked_in_at}, ra={attendance.checked_out_at}, duyệt={attendance.review}. Lý do: {reason.strip()}", actor=actor, schedule=schedule)
    return attendance


def token_digest(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def get_device(raw):
    if not isinstance(raw, str) or len(raw) != 64:
        raise PermissionDenied("Máy chưa được kích hoạt hoặc đã hết hạn.")
    device = KioskDevice.objects.filter(token_hash=token_digest(raw), is_active=True, expires_at__gt=timezone.now()).first()
    if not device:
        raise PermissionDenied("Máy chưa được kích hoạt hoặc đã bị thu hồi.")
    return device


def shared_session_digest(session_key):
    if not isinstance(session_key, str) or not 32 <= len(session_key) <= 64:
        raise PermissionDenied("Phiên chấm công của thiết bị đã hết hạn. Hãy mở lại trang Chấm công để bắt đầu lượt mới.")
    if not Session.objects.filter(session_key=session_key, expire_date__gt=timezone.now()).exists():
        raise PermissionDenied("Phiên chấm công không còn hợp lệ. Hãy tải lại trang để bắt đầu lượt mới.")
    return salted_hmac("workforce.shared_point", session_key, algorithm="sha256").hexdigest()


def challenge_source(raw_token, session_key):
    if raw_token and session_key:
        raise PermissionDenied("Không xác định được thiết bị hoặc phiên chấm công. Hãy tải lại trang và thử lại.")
    if session_key:
        return None, shared_session_digest(session_key)
    return get_device(raw_token), ""


@transaction.atomic
def activate_device(*, actor, name, previous_token=""):
    actor = manager(actor)
    if not name.strip() or len(name) > 100:
        raise ValidationError("Tên thiết bị phải có từ 1 đến 100 ký tự và không chứa ký tự điều khiển.")
    if previous_token:
        KioskDevice.objects.filter(token_hash=token_digest(previous_token)).update(is_active=False)
    raw = secrets.token_hex(32)
    device = KioskDevice.objects.create(name=name.strip(), token_hash=token_digest(raw), expires_at=timezone.now() + timedelta(days=30), created_by=actor)
    log("DEVICE_ACTIVATE", f"Kích hoạt máy {device.name} trong 30 ngày.", actor=actor, device=device)
    return device, raw


@transaction.atomic
def revoke_device(*, actor, device_id):
    actor = manager(actor)
    device = KioskDevice.objects.get(pk=device_id)
    device.is_active = False
    device.save(update_fields=("is_active",))
    log("DEVICE_REVOKE", f"Thu hồi máy {device.name}.", actor=actor, device=device)


def clock_target(employee, action, now):
    """Read eligibility before requesting movement, and recheck when recording."""
    schedules = WorkSchedule.objects.select_for_update().filter(employee=employee, status=WorkSchedule.Status.PUBLISHED)
    if action == "IN":
        candidates = list(schedules.filter(starts_at__lte=now + timedelta(hours=1), ends_at__gt=now))
        # At adjacent shifts, a clocked-in previous shift must be closed first.
        if Attendance.objects.filter(schedule__employee=employee, checked_in_at__isnull=False, checked_out_at__isnull=True).exists():
            raise ValidationError("Chưa thể vào ca mới vì còn lượt chấm công trước chưa có giờ ra. Vui lòng nhờ quản lý kiểm tra Bảng công.", code="open_shift")
        candidates = [s for s in candidates if not Attendance.objects.filter(schedule=s).exists()]
        if not candidates:
            upcoming = schedules.filter(starts_at__gt=now).order_by("starts_at").first()
            if upcoming:
                raise ValidationError("Chưa đến giờ vào ca. Bạn có thể chấm công từ 60 phút trước giờ bắt đầu; hãy kiểm tra lịch ca của mình hoặc nhờ quản lý.", code="outside_window")
            draft = WorkSchedule.objects.filter(employee=employee, status=WorkSchedule.Status.DRAFT, starts_at__lte=now+timedelta(hours=1), ends_at__gt=now).exists()
            if draft:
                raise ValidationError("Ca của bạn chưa được quản lý công bố nên chưa thể chấm công. Vui lòng nhờ quản lý kiểm tra lịch.", code="draft_shift")
            already = Attendance.objects.filter(schedule__in=schedules.filter(starts_at__lte=now+timedelta(hours=1), ends_at__gt=now)).exists()
            if already:
                raise ValidationError("Ca này đã có bản ghi chấm công nên hệ thống không tạo lượt trùng. Hãy kiểm tra Bảng công hoặc nhờ quản lý điều chỉnh.", code="already_recorded")
            raise ValidationError("Không tìm thấy ca đã công bố phù hợp với thời điểm hiện tại. Hãy kiểm tra ngày, giờ và trạng thái ca với quản lý.", code="no_schedule")
        if len(candidates) > 1:
            raise ValidationError("Có nhiều ca cùng phù hợp với thời điểm này. Chưa ghi công để tránh chọn nhầm ca; vui lòng nhờ quản lý kiểm tra lịch.", code="ambiguous_shift")
        return candidates[0], None
    elif action == "OUT":
        open_attendances = Attendance.objects.filter(
            schedule__employee=employee, checked_in_at__isnull=False, checked_out_at__isnull=True)
        rows = list(open_attendances.select_related("schedule").filter(
            schedule__in=schedules, review=Attendance.Review.PENDING,
            schedule__ends_at__gte=now-timedelta(hours=4)))
        if len(rows) > 1:
            raise ValidationError("Có nhiều lượt chấm công chưa ghi giờ ra trong thời hạn tự chấm. Chưa tạo bản ghi mới; vui lòng nhờ quản lý kiểm tra Bảng công.", code="ambiguous_open_shift")
        if not rows and open_attendances.exists():
            raise ValidationError("Còn lượt chấm công trước chưa có giờ ra hoặc đã quá thời hạn tự chấm. Chưa tạo bản ghi mới; vui lòng nhờ quản lý kiểm tra Bảng công.", code="open_shift_review")
        if not rows:
            raise ValidationError("Chưa tìm thấy lượt vào ca đang mở để ghi giờ ra. Nếu bạn đã vào ca, vui lòng nhờ quản lý kiểm tra Bảng công.", code="no_open_shift")
        attendance = rows[0]
        schedule = attendance.schedule
        if now <= attendance.checked_in_at:
            raise ValidationError("Chưa thể ghi giờ ra vì thời điểm hiện tại chưa sau giờ vào ca.")
        return schedule, attendance
    else:
        raise ValidationError("Không xác định được thao tác vào ca hay ra ca. Hãy tải lại trang và thử lại.")


def automatic_clock_action(employee, now):
    """Resolve from the ledger under workforce_lock; debounce across devices."""
    recent = Attendance.objects.filter(schedule__employee=employee).filter(
        models.Q(checked_in_at__gte=now-timedelta(seconds=60)) |
        models.Q(checked_out_at__gte=now-timedelta(seconds=60))).exists()
    if recent:
        raise ValidationError("Bạn vừa chấm công thành công trong 60 giây gần đây. Hệ thống tạm chặn lượt mới để tránh ghi trùng; hãy kiểm tra Bảng công hoặc chờ hết 60 giây rồi thử lại.", code="recent_clock")
    return "OUT" if Attendance.objects.filter(schedule__employee=employee,
        checked_in_at__isnull=False, checked_out_at__isnull=True).exists() else "IN"


@transaction.atomic
def record_clock(*, employee_id, action, device=None, session_key=None):
    workforce_lock()
    now = timezone.now()
    if device is not None:
        if session_key or not KioskDevice.objects.filter(pk=device.pk, is_active=True, expires_at__gt=now).exists():
            raise PermissionDenied("Thiết bị đã bị thu hồi.")
    else:
        shared_session_digest(session_key)
    employee = employee_ready(employee_id)
    schedule, attendance = clock_target(employee, action, now)
    if action == "IN":
        attendance = Attendance.objects.create(schedule=schedule, checked_in_at=now)
    else:
        attendance.checked_out_at = now
        attendance.revision += 1
        attendance.save(update_fields=("checked_out_at", "revision"))
    source = "trang chấm công chung" if device is None else "thiết bị đã kích hoạt"
    log("FACE_" + action, f"{employee.employee_code}: {'vào' if action == 'IN' else 'ra'} ca bằng khuôn mặt tại {source}.", schedule=schedule, device=device)
    return attendance


@transaction.atomic
def enroll_face(*, actor, employee_id, frames, consent):
    from .face import extract_frame, cosine, best_match, MODEL_VERSION
    actor = manager(actor)
    employee = employee_ready(employee_id)
    if consent is not True or not isinstance(frames, list) or len(frames) != 3:
        raise ValidationError("Cần xác nhận nhân viên đồng ý và chụp đủ 3 ảnh khuôn mặt riêng biệt trước khi lưu.")
    samples = [extract_frame(frame) for frame in frames]
    if len({sample["hash"] for sample in samples}) != 3:
        raise ValidationError("Ba mẫu phải là ba lần chụp riêng. Hãy chụp lại, không dùng lại cùng một ảnh.")
    vectors = [sample["vector"] for sample in samples]
    if any(cosine(vectors[0], v) < 0.45 for v in vectors[1:]):
        raise ValidationError("Ba mẫu khuôn mặt không khớp đủ tốt. Hãy chụp lại cùng một nhân viên, đủ sáng và nhìn rõ camera.")
    if best_match(vectors[0], FaceProfile.objects.exclude(employee=employee), threshold=0.45, margin=0):
        raise ValidationError("Mẫu khuôn mặt này gần trùng hồ sơ của nhân viên khác. Dừng đăng ký và nhờ quản lý kiểm tra trước.")
    profile, _ = FaceProfile.objects.update_or_create(employee=employee, defaults={"embeddings": vectors,
        "model_version": MODEL_VERSION, "consent_at": timezone.now(), "enrolled_by": actor})
    log("FACE_ENROLL", f"Đăng ký lại 3 mẫu khuôn mặt cho {employee.employee_code}; đã xác nhận đồng ý.", actor=actor)
    return profile


@transaction.atomic
def delete_face(*, actor, employee_id):
    actor = manager(actor)
    employee = EmployeeProfile.objects.get(pk=employee_id)
    FaceProfile.objects.filter(employee=employee).delete()
    FaceChallenge.objects.filter(employee=employee, used_at__isnull=True).update(used_at=timezone.now())
    log("FACE_DELETE", f"Xóa mẫu khuôn mặt của {employee.employee_code}.", actor=actor)


@transaction.atomic
def begin_challenge(*, action, raw_token=None, session_key=None):
    workforce_lock()
    device, digest = challenge_source(raw_token, session_key)
    if action not in ("AUTO", "IN", "OUT"):
        raise ValidationError("Không xác định được thao tác chấm công. Hãy tải lại trang và bắt đầu lại.")
    now = timezone.now()
    source_rows = FaceChallenge.objects.filter(device=device, session_digest=digest)
    latest = source_rows.order_by("-created_at").first()
    if latest and now - latest.created_at < timedelta(seconds=3):
        raise ValidationError("Bạn vừa bắt đầu một lượt chấm công. Hãy chờ vài giây rồi thử lại.")
    # Bound history without keeping camera images or templates in challenge rows.
    FaceChallenge.objects.filter(expires_at__lt=now-timedelta(days=1)).delete()
    source_rows.filter(used_at__isnull=True).update(used_at=now)
    return FaceChallenge.objects.create(id=uuid4(), device=device, session_digest=digest, action=action, is_automatic=action=="AUTO",
        poses=["CENTER", secrets.choice(("LEFT", "RIGHT")), "CENTER"], expires_at=now+timedelta(seconds=90))


@transaction.atomic
def process_frame(*, challenge_id, frame, raw_token=None, session_key=None):
    from .face import extract_frame, best_match, pose_matches, pose_feedback, MODEL_VERSION
    workforce_lock()
    device, digest = challenge_source(raw_token, session_key)
    challenge = FaceChallenge.objects.select_for_update().filter(pk=challenge_id, device=device, session_digest=digest).first()
    now = timezone.now()
    if not challenge or challenge.used_at or challenge.expires_at <= now:
        raise ValidationError("Lượt xác minh đã hết hạn hoặc đã hoàn tất, nên không thể dùng lại. Hãy bấm Chấm công để bắt đầu lượt mới.")
    if challenge.last_attempt_at and now - challenge.last_attempt_at < timedelta(milliseconds=600):
        raise ValidationError("Hãy giữ yên khuôn mặt một chút rồi mới chụp khung hình tiếp theo.")
    challenge.attempts += 1
    challenge.last_attempt_at = now
    if challenge.attempts > 24:
        challenge.used_at = now
        challenge.save()
        return {"ok": False, "done": True, "message": "Camera chưa hoàn tất xác minh sau nhiều lần thử. Hãy bắt đầu lại và làm theo hướng dẫn; nếu vẫn lỗi, nhờ quản lý kiểm tra."}
    identified_name = None
    recognition = {}
    feedback = {}
    try:
        sample = extract_frame(frame)
        if sample["hash"] in challenge.frame_hashes:
            raise ValidationError("Camera gửi lại một khung hình cũ. Hãy giữ yên trước camera và chờ hướng dẫn chụp tiếp.")
        profiles = FaceProfile.objects.select_related("employee").filter(model_version=MODEL_VERSION,
            employee__employment_status=EmploymentStatus.WORKING, employee__user__is_active=True, employee__job_position__is_active=True)
        match = best_match(sample["vector"], profiles)
        if not match:
            raise ValidationError("Chưa nhận diện được khuôn mặt đã đăng ký. Đưa mặt vào giữa khung, chọn nơi đủ sáng và thử lại; nếu tiếp tục lỗi, nhờ quản lý kiểm tra mẫu.", code="face_not_matched")
        profile = match[0]
        if challenge.employee_id and (profile.employee_id != challenge.employee_id or profile.updated_at != challenge.profile_version):
            challenge.used_at = now
            raise ValidationError("Hồ sơ nhân viên đã thay đổi trong lúc xác minh. Chưa ghi công; hãy bấm Chấm công để bắt đầu lại.")
        identified_name = profile.employee.full_name
        recognition = {"employee_code": profile.employee.employee_code, "similarity": round(match[1], 4),
            "threshold": settings.ATTENDANCE_FACE_THRESHOLD}
        if challenge.is_automatic:
            try:
                resolved = automatic_clock_action(profile.employee, now)
            except ValidationError:
                challenge.used_at = now
                raise
            if challenge.action != "AUTO" and challenge.action != resolved:
                challenge.used_at = now
                raise ValidationError("Trạng thái giờ công đã thay đổi trong lúc xác minh. Chưa ghi lượt này; hãy kiểm tra Bảng công rồi bắt đầu lại.", code="clock_changed")
            challenge.action = resolved
            challenge.employee = profile.employee
            challenge.profile_version = profile.updated_at
        # Explain schedule problems immediately after identifying the face.
        try:
            schedule, _ = clock_target(profile.employee, challenge.action, now)
        except ValidationError:
            challenge.used_at = now
            raise
        if challenge.step and challenge.neutral_yaw is None:
            challenge.used_at = now
            raise ValidationError("Lượt xác minh không còn đồng bộ. Chưa ghi công; hãy bấm Chấm công để bắt đầu lại.")
        expected_pose = challenge.poses[challenge.step]
        feedback = pose_feedback(sample["yaw"], expected_pose, challenge.neutral_yaw)
        if not pose_matches(sample["yaw"], expected_pose, challenge.neutral_yaw):
            raise ValidationError(feedback["instruction"], code="pose_mismatch")
        if challenge.step == 0:
            challenge.neutral_yaw = sample["yaw"]
        challenge.employee = profile.employee
        challenge.profile_version = profile.updated_at
        challenge.frame_hashes = [*challenge.frame_hashes, sample["hash"]]
        challenge.step += 1
        if challenge.step == len(challenge.poses):
            if now - challenge.created_at < timedelta(seconds=2):
                raise ValidationError("Lượt xác minh hoàn tất quá nhanh. Hãy giữ yên và làm theo đủ hướng dẫn rồi thử lại.")
            # A savepoint ensures a failed clock cannot leave a partial record.
            with transaction.atomic():
                attendance = record_clock(employee_id=profile.employee_id, action=challenge.action, device=device, session_key=session_key)
            challenge.used_at = now
            challenge.save()
            return {"ok": True, "done": True, "recorded": True, "identified": True, "name": profile.employee.full_name,
                    "message": f"{'Vào ca' if challenge.action == 'IN' else 'Ra ca'} thành công lúc {timezone.localtime(now):%H:%M:%S}.",
                    "shift": attendance.schedule.shift_name, "action": challenge.action, "recorded_at": now.isoformat(), **recognition}
        challenge.save()
        return {"ok": True, "done": False, "recorded": False, "identified": True, "name": profile.employee.full_name,
                "pose": challenge.poses[challenge.step], "step": challenge.step, "shift": schedule.shift_name,
                "action": challenge.action, **recognition, **pose_feedback(sample["yaw"], challenge.poses[challenge.step], challenge.neutral_yaw)}
    except ValidationError as error:
        if challenge.step >= len(challenge.poses):
            challenge.used_at = now
        challenge.save()
        code = getattr(error, "code", None) or getattr(error.error_list[0], "code", None) or "camera"
        return {"ok": False, "done": bool(challenge.used_at), "recorded": False, "identified": bool(identified_name),
                "name": identified_name, "code": code, "step": min(challenge.step, 2),
                "message": " ".join(error.messages), "action": challenge.action, **recognition, **feedback}
