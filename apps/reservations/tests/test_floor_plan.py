from datetime import datetime, time, timedelta
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.bookings.models import Booking
from apps.reservations import services
from apps.reservations.forms import ReservationDetailsForm
from apps.reservations.models import Reservation
from apps.seating.models import Area, DiningTable


class FloorPlanTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.area = Area.objects.create(name="Phòng chính", floor=1, window_side="left")
        cls.window = DiningTable.objects.create(code="CS01", area=cls.area, capacity=6,
            position="WINDOW", map_column=1, map_row=1)
        cls.center = DiningTable.objects.create(code="TT01", area=cls.area, capacity=4,
            position="CENTER", map_column=3, map_row=1)
        cls.other_area = Area.objects.create(name="Sân vườn", floor=0)
        cls.outdoor = DiningTable.objects.create(code="SV01", area=cls.other_area, capacity=2, position="OUTDOOR")
        cls.arrival = timezone.make_aware(datetime.combine(timezone.localdate() + timedelta(days=1), time(12)))

    def request_row(self, **extra):
        data = dict(full_name="Khách chọn bàn", phone="0912345678", starts_at=self.arrival,
            party_size=4, duration_minutes=120, mode="TABLE", items=[], request_key=uuid4(), source_digest="a" * 64)
        return services.create_request(**{**data, **extra})

    def snapshot(self, **extra):
        return self.client.get(reverse("online_reservations:floor_plan"), {
            "starts_at": self.arrival.strftime("%Y-%m-%dT%H:%M"), "party_size": 4, **extra,
        })

    def test_customer_gets_exact_table_even_when_another_table_ranks_first(self):
        row = self.request_row(preferred_table_id=self.window.pk)
        self.assertEqual(row.preferred_table_id, self.window.pk)
        self.assertEqual(row.booking.table_id, self.window.pk)
        self.assertEqual(row.status, "CONFIRMED")

    def test_busy_choice_rejected_without_silently_assigning_another_table(self):
        self.request_row(preferred_table_id=self.window.pk)
        with self.assertRaisesMessage(ValidationError, "không còn trống"):
            self.request_row(preferred_table_id=self.window.pk)
        self.assertEqual(Reservation.objects.count(), 1)
        self.assertEqual(Booking.objects.count(), 1)

    def test_auto_assignment_still_works_without_a_table_choice(self):
        row = self.request_row()
        self.assertIsNone(row.preferred_table_id)
        self.assertEqual(row.booking.table_id, self.center.pk)

    def test_online_service_caps_late_arrival_before_checking_selected_table(self):
        start = self.arrival.replace(hour=21, minute=0)
        row = self.request_row(starts_at=start, duration_minutes=120, preferred_table_id=self.window.pk)
        self.assertEqual(row.duration_minutes, 60)
        self.assertEqual(row.booking.duration_minutes, 60)
        self.assertEqual(timezone.localtime(row.booking.ends_at).hour, 22)

    def test_online_service_rejects_after_last_arrival_without_creating_rows(self):
        with self.assertRaises(ValidationError):
            self.request_row(starts_at=self.arrival.replace(hour=21, minute=1))
        self.assertFalse(Reservation.objects.exists())
        self.assertFalse(Booking.objects.exists())

    def test_chosen_table_must_fit_area_capacity_and_seating_need(self):
        for extra in ({"preferred_table_id": self.outdoor.pk},
                {"preferred_table_id": self.window.pk, "area_id": self.other_area.pk},
                {"preferred_table_id": self.window.pk, "seating_need": "MULTIPLE"},
                {"preferred_table_id": 999999}):
            with self.subTest(extra=extra), self.assertRaises(ValidationError):
                self.request_row(**extra)
        self.assertFalse(Reservation.objects.exists())

    def test_inactive_or_cleaning_table_cannot_be_selected(self):
        for values in ({"is_active": False}, {"is_active": True, "status": "CLEANING"}):
            DiningTable.objects.filter(pk=self.window.pk).update(**values)
            with self.assertRaises(ValidationError):
                self.request_row(preferred_table_id=self.window.pk)

    def test_snapshot_has_floors_positions_and_capacity_states_without_guest_data(self):
        self.request_row(preferred_table_id=self.window.pk)
        response = self.snapshot()
        self.assertEqual(response.status_code, 200)
        data = response.json()
        first_floor = next(area for area in data["areas"] if area["floor"] == 1)
        self.assertEqual(first_floor["window_side"], "left")
        tables = {table["id"]: table for area in data["areas"] for table in area["tables"]}
        self.assertEqual(tables[self.window.pk]["state"], "unavailable")
        self.assertEqual(tables[self.center.pk]["state"], "available")
        self.assertEqual(tables[self.outdoor.pk]["state"], "too_small")
        self.assertEqual(tables[self.window.pk]["position_label"], "Cạnh cửa sổ")
        self.assertEqual(tables[self.window.pk]["column"], 1)
        self.assertNotContains(response, "0912345678")
        self.assertNotContains(response, "Khách chọn bàn")
        self.assertIn("no-store", response["Cache-Control"])

    def test_snapshot_respects_area_filter_and_hides_inactive_tables(self):
        DiningTable.objects.filter(pk=self.window.pk).update(is_active=False)
        data = self.snapshot(area=self.area.pk).json()
        self.assertEqual(len(data["areas"]), 1)
        self.assertEqual([table["id"] for table in data["areas"][0]["tables"]], [self.center.pk])

    def test_invalid_snapshot_inputs_return_validation_errors(self):
        for extra in ({"party_size": 0}, {"party_size": 101}, {"starts_at": "invalid"},
                {"starts_at": self.arrival.replace(hour=2).strftime("%Y-%m-%dT%H:%M")}, {"area": "unknown"}):
            with self.subTest(extra=extra):
                response = self.snapshot(**extra)
                self.assertEqual(response.status_code, 400)
                self.assertIn("errors", response.json())

    def test_choice_survives_details_choice_review_and_final_submission(self):
        response = self.client.post(reverse("online_reservations:create"), {
            "step": "details", "request_key": str(uuid4()), "full_name": "Khách chọn bàn",
            "phone": "0912345678", "starts_at": self.arrival.strftime("%Y-%m-%dT%H:%M"),
            "party_size": 4, "area": self.area.pk,
        })
        self.assertRedirects(response, reverse("online_reservations:select_table"))
        self.assertRedirects(self.client.post(reverse("online_reservations:select_table"), {"preferred_table": self.window.pk}), reverse("online_reservations:choice"))
        self.client.post(reverse("online_reservations:choice"), {"decision": "no"})
        review = self.client.get(reverse("online_reservations:review"))
        self.assertContains(review, "CS01")
        self.assertContains(review, "Cạnh cửa sổ")
        self.assertEqual(review.context["details"]["preferred_table"], self.window)
        self.assertEqual(self.client.post(reverse("online_reservations:review"), {"agree": "on"}).status_code, 302)
        row = Reservation.objects.get()
        self.assertEqual(row.booking.table_id, self.window.pk)
        self.assertContains(self.client.get(reverse("online_reservations:detail", args=[row.access_token])), "CS01")

    def save_visit(self):
        return self.client.post(reverse("online_reservations:create"), {
            "step":"details", "request_key":str(uuid4()), "full_name":"Khách chọn bàn", "phone":"0912345678",
            "starts_at":self.arrival.strftime("%Y-%m-%dT%H:%M"), "party_size":4, "area":self.area.pk,
        })

    def test_table_selection_has_its_own_page_and_requires_visit_details(self):
        self.assertRedirects(self.client.get(reverse("online_reservations:select_table")), reverse("online_reservations:create"))
        self.save_visit()
        page=self.client.get(reverse("online_reservations:select_table"))
        self.assertContains(page, "data-floor-plan-form")
        self.assertContains(page, '<select id="reservation-floor-select"')
        self.assertContains(page, 'name="preferred_table"')
        self.assertNotContains(page, "or-booking-photo")
        self.assertNotContains(page, 'name="phone"')
        self.assertFalse(Reservation.objects.exists())

    def test_table_page_uses_saved_visit_instead_of_posted_hidden_fields(self):
        self.save_visit()
        response=self.client.post(reverse("online_reservations:select_table"), {
            "preferred_table":self.outdoor.pk,"party_size":1,"area":self.other_area.pk,
        })
        self.assertEqual(response.status_code,200)
        self.assertIn("preferred_table",response.context["form"].errors)
        self.assertTrue(self.client.session["reservation_draft"]["needs_table_selection"])

    def test_change_table_from_review_preserves_visit_and_flow(self):
        self.save_visit()
        self.client.post(reverse("online_reservations:select_table"),{"preferred_table":self.window.pk})
        self.client.post(reverse("online_reservations:choice"),{"decision":"no"})
        page=self.client.get(reverse("online_reservations:select_table"))
        self.assertEqual(str(page.context["form"]["preferred_table"].value()),str(self.window.pk))
        response=self.client.post(reverse("online_reservations:select_table"),{"preferred_table":self.center.pk})
        self.assertRedirects(response,reverse("online_reservations:review"))
        self.assertEqual(self.client.session["reservation_draft"]["details"]["full_name"],"Khách chọn bàn")
        self.assertEqual(self.client.get(reverse("online_reservations:review")).context["details"]["preferred_table"],self.center)

    def test_all_floors_are_visible_on_the_table_page_even_with_old_area_preference(self):
        self.save_visit()
        session=self.client.session
        draft=session["reservation_draft"]
        draft["details"]["area"]=str(self.area.pk)
        session["reservation_draft"]=draft;session.save()
        page=self.client.get(reverse("online_reservations:select_table"))
        self.assertEqual(page.context["form"]["area"].value(),"")
        self.assertContains(page,"Chọn tầng")

    def test_selecting_a_table_on_another_floor_updates_its_area_in_the_draft(self):
        self.save_visit()
        DiningTable.objects.filter(pk=self.outdoor.pk).update(capacity=4)
        response=self.client.post(reverse("online_reservations:select_table"),{"preferred_table":self.outdoor.pk})
        self.assertRedirects(response,reverse("online_reservations:choice"))
        self.assertEqual(self.client.session["reservation_draft"]["details"]["area"],str(self.other_area.pk))

    def test_form_rejects_capacity_and_area_mismatch(self):
        base = {"full_name": "Khách", "phone": "0912345678", "starts_at": self.arrival.strftime("%Y-%m-%dT%H:%M"),
            "party_size": 4, "request_key": str(uuid4()), "preferred_table": self.outdoor.pk, "area": self.area.pk}
        form = ReservationDetailsForm(base, booking_flow="table")
        self.assertFalse(form.is_valid())
        self.assertIn("preferred_table", form.errors)

    def test_map_coordinates_must_be_paired_in_range_and_not_overlap(self):
        for extra in ({"map_column": 1}, {"map_column": 7, "map_row": 1},
                {"map_column": 1, "map_row": 13}, {"map_column": 1, "map_row": 1}):
            table = DiningTable(code="NEW", area=self.area, capacity=4, **extra)
            with self.subTest(extra=extra), self.assertRaises(ValidationError):
                table.full_clean()
