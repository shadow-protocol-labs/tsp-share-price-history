import csv
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from update_tsp_history import (
    CORE_FUNDS, merge_history, read_prices, reconcile_prices, validate_export_range,
)

TODAY = date(2026, 12, 20)
D1, D2, D3 = date(2026, 12, 16), date(2026, 12, 17), date(2026, 12, 18)
FUNDS = sorted(CORE_FUNDS) + ["L Income"]


def row(price="10.0000", lifecycle="20.0000"):
    return {**dict.fromkeys(CORE_FUNDS, price), "L Income": lifecycle}


def write(path, prices, label="Date"):
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([label, *FUNDS])
        for day, values in sorted(prices.items()):
            writer.writerow([day.isoformat(), *(values.get(f, "") for f in FUNDS)])


class ReconciliationTests(unittest.TestCase):
    def test_backfill_missing_dates_and_cells(self):
        existing = {D1: row(lifecycle=""), D3: row()}
        source = {D1: row(), D2: row(), D3: row(price="10.0", lifecycle="")}
        merged = reconcile_prices(existing, source, require_coverage=True)
        self.assertEqual(set(merged), {D1, D2, D3})
        self.assertEqual(merged[D1]["L Income"], "20.0000")
        self.assertEqual(merged[D3]["C Fund"], "10.0000")
        self.assertEqual(merged[D3]["L Income"], "20.0000")
        self.assertEqual(existing[D1]["L Income"], "")

    def test_conflicting_numeric_value_rejected(self):
        with self.assertRaisesRegex(ValueError, "conflicting published prices"):
            reconcile_prices({D1: row()}, {D1: row("11")})

    def test_missing_source_date_rejected(self):
        with self.assertRaisesRegex(ValueError, "omitted previously published dates"):
            reconcile_prices({D1: row(), D2: row(), D3: row()},
                             {D1: row(), D3: row()}, require_coverage=True)

    def test_disconnected_source_rejected(self):
        with self.assertRaisesRegex(ValueError, "latest published date"):
            reconcile_prices({D1: row()}, {D2: row()}, require_coverage=True)

    def test_no_interpolation(self):
        merged = reconcile_prices({D1: row()}, {D1: row(), D3: row()}, require_coverage=True)
        self.assertNotIn(D2, merged)

    def test_full_history_requires_initial_coverage(self):
        with self.assertRaisesRegex(ValueError, "beginning of published"):
            reconcile_prices({D1: row(), D3: row()}, {D3: row()},
                             require_coverage=True, price_range="all")

    def test_365_coverage(self):
        prices = {d: row() for i in range(366)
                  if (d := TODAY - timedelta(days=i)).weekday() < 5}
        validate_export_range(prices, "365", today=TODAY)
        with self.assertRaisesRegex(ValueError, "coverage"):
            validate_export_range({D1: row(), D3: row()}, "365", today=TODAY)
        with self.assertRaisesRegex(ValueError, "recent published"):
            validate_export_range({date(2024, 1, 1): row()}, "365", today=TODAY)

    def test_all_range(self):
        validate_export_range({date(2003, 6, 2): row(), D3: row()}, "all", today=TODAY)
        with self.assertRaisesRegex(ValueError, "Full-history"):
            validate_export_range({D1: row(), D3: row()}, "all", today=TODAY)

    def test_header_validation(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.csv"
            write(path, {D1: row()}, label="Last 365 days")
            read_prices(path, expected_range="365")
            with self.assertRaisesRegex(ValueError, "Expected range"):
                read_prices(path, expected_range="5")

    def test_audit_is_read_only_and_merge_idempotent(self):
        with TemporaryDirectory() as tmp, patch("update_tsp_history.eastern_today", return_value=TODAY):
            history, source, candidate = [Path(tmp) / f"{p}.csv" for p in ("history", "source", "candidate")]
            write(history, {D1: row(), D3: row()})
            write(source, {D1: row(), D2: row(), D3: row()})
            original = history.read_bytes()
            opts = {"price_range": "5", "require_coverage": True}
            self.assertFalse(merge_history(source, history, candidate, audit_only=True, **opts))
            self.assertEqual(history.read_bytes(), original)
            self.assertFalse(candidate.exists())
            self.assertTrue(merge_history(source, history, candidate, **opts))
            self.assertEqual(set(read_prices(history)[1]), {D1, D2, D3})
            self.assertFalse(merge_history(source, history, candidate, **opts))
            final = history.read_bytes()
            write(source, {D1: row("11"), D2: row(), D3: row()})
            with self.assertRaisesRegex(ValueError, "conflicting"):
                merge_history(source, history, candidate, **opts)
            self.assertEqual(history.read_bytes(), final)


if __name__ == "__main__":
    unittest.main()
