import csv
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ai_tools.forecast_bootstrap import build_bootstrap_input
from ai_tools.forecast_store import atomic_bytes, csv_bytes, read_daily, source_directory


class BootstrapInputTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cutover = date(2026, 12, 6)
        self.seed = self.root / "seed.csv"
        self.output = self.root / "input.csv"
        self.rows = [{"ngay": str(self.cutover - timedelta(days=120-i)), "so_don": "40"}
                     for i in range(120)]
        self.save_seed()

    def save_seed(self):
        atomic_bytes(self.seed, csv_bytes(self.rows, ["ngay", "so_don"]))

    def live(self, counts):
        path = self.root / "live.csv"
        rows = [{"ngay": str(self.cutover + timedelta(days=i)), "so_don": str(count),
                 "nguon_du_lieu": "application_export"} for i, count in enumerate(counts)]
        atomic_bytes(path, csv_bytes(rows, ["ngay", "so_don", "nguon_du_lieu"]))
        return path

    def test_first_run_uses_seed_without_changing_it(self):
        before = self.seed.read_bytes()
        rows = build_bootstrap_input(self.seed, None, self.cutover, self.cutover, self.output)
        self.assertEqual(len(rows), 120)
        self.assertEqual({row["row_origin"] for row in rows}, {"seed"})
        self.assertEqual(read_daily(self.output, "bootstrap_live")[-1]["ngay"], "2026-12-05")
        self.assertEqual(self.seed.read_bytes(), before)

    def test_new_days_use_database_counts_including_zero_without_summing_overlap(self):
        self.rows.extend({"ngay": str(self.cutover + timedelta(days=i)), "so_don": "999"}
                         for i in range(2))
        self.save_seed()
        rows = build_bootstrap_input(self.seed, self.live([3, 0]), self.cutover,
                                     self.cutover + timedelta(days=2), self.output)
        self.assertEqual(len(rows), 122)
        self.assertEqual([row["so_don"] for row in rows[-2:]], ["3", "0"])
        self.assertEqual({row["row_origin"] for row in rows[-2:]}, {"application_export"})
        self.assertEqual(sum(int(row["so_don"]) for row in rows), 4803)

    def test_rerun_rebuilds_from_database_corrections_without_appending_duplicates(self):
        reference = self.cutover + timedelta(days=1)
        build_bootstrap_input(self.seed, self.live([3]), self.cutover, reference, self.output)
        rows = build_bootstrap_input(self.seed, self.live([5]), self.cutover, reference, self.output)
        self.assertEqual(len(rows), 121)
        self.assertEqual(rows[-1]["so_don"], "5")

    def test_missing_blank_negative_duplicate_or_out_of_order_seed_is_rejected(self):
        original = [dict(row) for row in self.rows]
        for defect in ("gap", "blank", "negative", "duplicate", "unordered"):
            with self.subTest(defect=defect):
                self.rows = [dict(row) for row in original]
                if defect == "gap": self.rows.pop(10)
                elif defect == "blank": self.rows[10]["so_don"] = ""
                elif defect == "negative": self.rows[10]["so_don"] = "-1"
                elif defect == "duplicate": self.rows.insert(10, dict(self.rows[10]))
                else: self.rows[9], self.rows[10] = self.rows[10], self.rows[9]
                self.save_seed()
                with self.assertRaises(ValueError):
                    build_bootstrap_input(self.seed, None, self.cutover, self.cutover, self.output)

    def test_gap_between_seed_and_live_or_missing_live_export_never_generates_data(self):
        with self.assertRaises(ValueError):
            build_bootstrap_input(self.seed, None, self.cutover + timedelta(days=1),
                                  self.cutover + timedelta(days=1), self.output)
        with self.assertRaises(ValueError):
            build_bootstrap_input(self.seed, None, self.cutover,
                                  self.cutover + timedelta(days=1), self.output)
        with self.assertRaises(ValueError):
            build_bootstrap_input(self.seed, self.live([3]), self.cutover,
                                  self.cutover + timedelta(days=2), self.output)

    def test_hybrid_origins_cannot_masquerade_as_pure_application_data(self):
        build_bootstrap_input(self.seed, None, self.cutover, self.cutover, self.output)
        with self.assertRaises(ValueError):
            read_daily(self.output, "application_export")
        with self.output.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        rows[0]["row_origin"] = "application_export"
        atomic_bytes(self.output, csv_bytes(rows, list(rows[0])))
        with self.assertRaises(ValueError):
            read_daily(self.output, "bootstrap_live")


if __name__ == "__main__":
    unittest.main()
