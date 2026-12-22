from importlib import import_module
from types import SimpleNamespace

from django.apps import apps
from django.db import connection
from django.test import TestCase

from apps.seating.models import Area, DiningTable


class RestaurantModelTests(TestCase):
    def test_second_floor_adds_four_tables_and_is_idempotent(self):
        Area.objects.create(name="Tầng trệt")
        migration=import_module("apps.seating.migrations.0008_add_second_floor")
        for _ in range(2):
            migration.add_second_floor(apps,SimpleNamespace(connection=connection))
        area=Area.objects.get(name="Lầu 2")
        self.assertEqual(area.floor,2)
        self.assertEqual(area.tables.count(),4)
        self.assertEqual(set(area.tables.values_list("code",flat=True)),{"L201","L202","L203","L204"})

    def apply_model(self):
        migration=import_module("apps.seating.migrations.0007_design_restaurant_floor_plan")
        migration.design_restaurant(apps,SimpleNamespace(connection=connection))

    def test_proposed_model_positions_existing_tables_without_changing_capacity_or_state(self):
        ground=Area.objects.create(name="Tầng trệt")
        upper=Area.objects.create(name="Lầu 1")
        private=Area.objects.create(name="Phòng VIP")
        table=DiningTable.objects.create(code="T01",area=ground,capacity=6,status="RESERVED")
        window=DiningTable.objects.create(code="L02",area=upper,capacity=4)
        vip=DiningTable.objects.create(code="VIP01",area=private,capacity=8)
        self.apply_model()
        table.refresh_from_db();upper.refresh_from_db();window.refresh_from_db();vip.refresh_from_db()
        self.assertEqual((table.map_column,table.map_row,table.position),(2,2,"WINDOW"))
        self.assertEqual((table.capacity,table.status),(6,"RESERVED"))
        self.assertEqual((upper.floor,upper.window_side),(1,"right"))
        self.assertEqual((window.map_column,window.position),(5,"WINDOW"))
        self.assertEqual(vip.position,"PRIVATE")

    def test_model_preserves_custom_coordinates_and_avoids_occupied_cells(self):
        ground=Area.objects.create(name="Tầng trệt",window_side="top")
        custom=DiningTable.objects.create(code="T01",area=ground,capacity=4,map_column=4,map_row=4,position="WALL")
        DiningTable.objects.create(code="CUSTOM",area=ground,capacity=4,map_column=5,map_row=2)
        unplaced=DiningTable.objects.create(code="T02",area=ground,capacity=4)
        self.apply_model()
        custom.refresh_from_db();unplaced.refresh_from_db();ground.refresh_from_db()
        self.assertEqual((custom.map_column,custom.map_row,custom.position),(4,4,"WALL"))
        self.assertIsNone(unplaced.map_column)
        self.assertEqual(ground.window_side,"top")
