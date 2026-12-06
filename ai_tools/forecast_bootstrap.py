"""Combine immutable seed history with authoritative application daily counts.

Standard library only. Dates and counts are never shifted or added together.
The caller provides the confirmed first live-observation date, inclusive.
"""
import csv
import re
from datetime import date, timedelta
from pathlib import Path

from .forecast_store import atomic_bytes, csv_bytes, read_daily, training_rows

SOURCE = "bootstrap_live"
FIELDS = ["ngay", "so_don", "nguon_du_lieu", "row_origin"]


def build_bootstrap_input(seed_path, live_path, live_from, reference_date, output):
    if live_from > reference_date:
        raise ValueError("Live observation cannot start after the forecast reference date")
    with Path(seed_path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"ngay", "so_don"}.issubset(reader.fieldnames or []):
            raise ValueError("Seed CSV requires ngay,so_don columns")
        seed_rows = list(reader)
    if not seed_rows:
        raise ValueError("Seed CSV is empty")
    rows = []
    previous = None
    for row in seed_rows:
        day = date.fromisoformat(row["ngay"])
        if previous is not None and day != previous + timedelta(days=1):
            raise ValueError("Seed CSV dates must be consecutive, unique and ordered")
        if not re.fullmatch(r"[0-9]+", row["so_don"]):
            raise ValueError("Seed counts must be nonnegative integers")
        previous = day
        if day < live_from:
            rows.append({"ngay": day.isoformat(), "so_don": row["so_don"],
                         "nguon_du_lieu": SOURCE, "row_origin": "seed"})
    if not rows or rows[-1]["ngay"] != (live_from - timedelta(days=1)).isoformat():
        raise ValueError("Seed history must reach the day before live observation; no filling gaps")
    if live_from < reference_date:
        if live_path is None:
            raise ValueError("Live application export is required after the observation start")
        live_rows = read_daily(live_path, "application_export")
        expected = [str(live_from + timedelta(days=i))
                    for i in range((reference_date - live_from).days)]
        if [row["ngay"] for row in live_rows] != expected:
            raise ValueError("Live export must cover every observed day through yesterday")
        rows.extend({"ngay": row["ngay"], "so_don": row["so_don"],
                     "nguon_du_lieu": SOURCE, "row_origin": "application_export"}
                    for row in live_rows)
    output = Path(output)
    atomic_bytes(output, csv_bytes(rows, FIELDS))
    training_rows(output, SOURCE, reference_date)
    return rows
