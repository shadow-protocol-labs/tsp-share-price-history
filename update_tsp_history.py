#!/usr/bin/env python3
"""Merge TSP share prices into a historical CSV from the browser or a local export."""

import argparse
import csv
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
import fcntl
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

URL = "https://www.tsp.gov/share-price-history/"
CORE_FUNDS = {"G Fund", "F Fund", "C Fund", "S Fund", "I Fund"}
RANGE_LABELS = {
    "5": re.compile(r"(?:last\s+)?5\s+days?", re.I),
    "365": re.compile(r"(?:last\s+)?(?:365\s+days?|1\s+years?|12\s+months?)", re.I),
    "all": re.compile(r"all\s+time", re.I),
}
HISTORY_START = date(2003, 6, 2)


def eastern_today():
    return datetime.now(ZoneInfo("America/New_York")).date()


def parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return datetime.strptime(value, "%b %d, %Y").date()


def read_prices(path: Path, *, expected_range: str | None = None):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, strict=True)
        header = [column.strip() for column in next(reader, [])]
        funds = header[1:]
        if len(set(funds)) != len(funds) or not CORE_FUNDS.issubset(funds):
            raise ValueError(f"{path.name} has missing or duplicate fund columns.")
        if expected_range and not RANGE_LABELS[expected_range].fullmatch(header[0]):
            raise ValueError(f"Expected range {expected_range}, got {header[0]!r}.")

        prices = {}
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            # TSP omits trailing Lifecycle columns on some historical rows.
            if len(row) > len(header):
                raise ValueError(f"{path.name} has an invalid row at line {reader.line_num}.")
            price_date = parse_date(row[0].strip())
            if price_date in prices:
                raise ValueError(f"{path.name} repeats {price_date}.")
            values = dict(zip(funds, (cell.strip() for cell in row[1:])))
            if not CORE_FUNDS.issubset(values):
                raise ValueError(f"{path.name} is missing core fund prices on {price_date}.")
            for fund, value in values.items():
                if value or fund in CORE_FUNDS:
                    try:
                        price = Decimal(value)
                        if not price.is_finite() or price <= 0:
                            raise InvalidOperation
                    except InvalidOperation:
                        raise ValueError(f"Invalid price for {fund} on {price_date}.") from None
            prices[price_date] = values

    if not prices:
        raise ValueError(f"{path.name} contains no price rows.")
    return funds, prices


def download_csv(output: Path, headless: bool, price_range: str = "5") -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless)
        page = browser.new_page(accept_downloads=True)
        page.set_default_timeout(20_000)
        response = page.goto(URL, wait_until="domcontentloaded", timeout=30_000)
        if response is not None and not response.ok:
            raise ValueError(f"TSP returned HTTP {response.status}.")

        from time import monotonic
        from playwright.sync_api import TimeoutError as PlaywrightTimeout

        tab = page.get_by_role("tab", name="All share prices", exact=True)
        selected = page.get_by_role("tab", name="All share prices", exact=True, selected=True)
        tab.wait_for(state="visible")
        graph = "svg.highcharts-root path.highcharts-graph:visible"
        print("Waiting for the initial Lifecycle chart to draw...", flush=True)
        lifecycle = page.get_by_role("tabpanel", name="Lifecycle funds")
        lifecycle.locator(graph).first.wait_for(state="visible", timeout=30_000)
        print("Initial chart drawn. Switching tabs.", flush=True)

        # TSP can display the tab before it responds to clicks.
        deadline = monotonic() + 30
        while not selected.is_visible():
            if monotonic() >= deadline:
                raise ValueError("TSP did not activate the All share prices tab.")
            tab.click(timeout=5_000)
            try:
                selected.wait_for(state="visible", timeout=2_000)
            except PlaywrightTimeout:
                continue

        panel = page.get_by_role("tabpanel", name="All share prices")
        panel.wait_for(state="visible")

        label = RANGE_LABELS[price_range]
        applied = panel.get_by_role(
            "button", name=re.compile(r"^" + label.pattern + r"\b", re.I)
        )
        if not applied.is_visible():
            # The button name includes the selected range and the dropdown icon.
            period = panel.get_by_role("button", name=re.compile(
                r"YTD|year.to.date|last .*days?|\d+\s+days?|months?|years?|all time|specific day|custom date",
                re.I,
            ))
            period.click()
            panel.locator("label").filter(
                has_text=re.compile(r"^\s*(?:" + label.pattern + r")\s*$", re.I)
            ).click()
        applied.wait_for(state="visible")

        print("Waiting for the All share prices chart to draw...", flush=True)
        panel.locator(graph).first.wait_for(state="visible", timeout=30_000)
        print("All-prices chart drawn. Opening Actions.", flush=True)
        page.get_by_role("button", name="Actions", exact=True).click()
        with page.expect_download(timeout=30_000) as pending:
            page.get_by_role("menuitem", name="Download CSV", exact=True).click()
        pending.value.save_as(output)
        # Reject a stale chart or unexpected selected export, even if the UI changed.
        _, prices = read_prices(output, expected_range=price_range)
        validate_export_range(prices, price_range)


def validate_export_range(prices, price_range, *, today=None):
    today = today or eastern_today()
    first, latest = min(prices), max(prices)
    if latest > today or (today - latest).days > 7:
        raise ValueError(f"Export ends on {latest}; expected recent published prices as of {today}.")
    if price_range == "5" and (latest - first).days > 14:
        raise ValueError(f"Five-day export spans {first} to {latest}.")
    if price_range == "365":
        expected = today - timedelta(days=365)
        if abs((first - expected).days) > 7 or len(prices) < 200:
            raise ValueError(f"365-day export has insufficient or unexpected coverage: "
                             f"{first} to {latest}, {len(prices)} dates.")
    if price_range == "all" and first > HISTORY_START:
        raise ValueError(f"Full-history export starts at {first}, after {HISTORY_START}.")
    print(f"Validated {price_range} export: {first} to {latest}, {len(prices)} dates.")


def reconcile_prices(prices, recent_prices, *, require_coverage=False, price_range=None):
    """Return a new merged mapping; never remove or overwrite a published value."""
    if require_coverage and prices:
        first, latest = min(recent_prices), max(recent_prices)
        if max(prices) not in recent_prices:
            raise ValueError(f"Export does not contain latest published date {max(prices)}; "
                             "run a longer reconciliation.")
        if price_range == "all" and first > min(prices):
            raise ValueError("Full-history export omits the beginning of published history.")
        coverage_start = min(first, eastern_today() - timedelta(days=365)) if price_range == "365" else first
        absent = sorted(d for d in prices if coverage_start <= d <= latest and d not in recent_prices)
        if absent:
            raise ValueError("Source omitted previously published dates: " +
                             ", ".join(map(str, absent)))
    merged = {d: values.copy() for d, values in prices.items()}
    conflicts, added, filled = [], [], 0
    for price_date, values in sorted(recent_prices.items()):
        if price_date not in merged:
            merged[price_date] = {}
            added.append(price_date)
        row = merged[price_date]
        for fund, value in values.items():
            if not value:
                continue  # never erase existing Lifecycle prices
            old = row.get(fund)
            if old and Decimal(old) != Decimal(value):
                conflicts.append(f"{price_date} {fund}: existing={old}, source={value}")
            elif not old:
                if price_date in prices:
                    filled += 1
                row[fund] = value
    if conflicts:
        raise ValueError(f"{len(conflicts)} conflicting published prices; no changes made:\n" +
                         "\n".join(conflicts))
    print(f"Reconciliation: {len(added)} new dates, {filled} missing fund cells filled.")
    if added:
        print("New dates: " + ", ".join(map(str, added)))
    return merged


def merge_history(
    export: Path, history: Path, candidate: Path, *,
    price_range: str | None = None, require_coverage: bool = False,
    audit_only: bool = False,
) -> bool:
    recent_funds, recent_prices = read_prices(export)
    if price_range:
        validate_export_range(recent_prices, price_range)
    if history.exists():
        funds, prices = read_prices(history)
    else:
        funds, prices = [], {}
    if require_coverage and not prices:
        raise ValueError("Reconciliation requires an existing historical CSV.")
    funds.extend(fund for fund in recent_funds if fund not in funds)
    merged = reconcile_prices(prices, recent_prices, require_coverage=require_coverage,
                              price_range=price_range)
    if audit_only:
        print("Audit only: historical data and README unchanged.")
        return False
    prices = merged

    with candidate.open("w", encoding="utf-8", newline="") as target:
        writer = csv.writer(target, lineterminator="\n")
        writer.writerow(["Date", *funds])
        for price_date, values in sorted(prices.items()):
            writer.writerow([price_date.isoformat(), *(values.get(fund, "") for fund in funds)])

    # Refresh only the README belonging to the repository's published dataset.
    root = Path(__file__).resolve().parent
    if history.resolve() == root / "data" / "tsp-share-price-history.csv":
        readme = root / "README.md"
        original = readme.read_text(encoding="utf-8")
        updated = re.sub(
            r"(?m)^\*\*Latest price date:\*\* \d{4}-\d{2}-\d{2} <!-- latest-price-date -->$",
            f"**Latest price date:** {max(prices).isoformat()} <!-- latest-price-date -->",
            original,
        )
        if updated != original:
            staged = candidate.parent / "README.md"
            staged.write_text(updated, encoding="utf-8")
            staged.replace(readme)

    if history.exists() and candidate.read_bytes() == history.read_bytes():
        return False
    candidate.replace(history)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("tsp-share-price-history.csv"))
    parser.add_argument("--input-csv", type=Path, help="Merge a local TSP CSV without opening a browser.")
    parser.add_argument("--headless", action="store_true", help="Hide the browser window.")
    parser.add_argument("--range", choices=RANGE_LABELS, dest="price_range",
                        help="Export range: 5 (default browser range), 365, or all.")
    parser.add_argument("--reconcile", action="store_true",
                        help="Require overlap and coverage against the existing history.")
    parser.add_argument("--audit-only", action="store_true",
                        help="Validate reconciliation without modifying history or README.")
    args = parser.parse_args()

    if (args.reconcile or args.audit_only) and not args.price_range:
        parser.error("--reconcile and --audit-only require an explicit --range.")
    history = args.output.resolve()
    try:
        if args.input_csv and args.input_csv.resolve() == history:
            raise ValueError("Choose separate paths for the input export and historical CSV.")
        history.parent.mkdir(parents=True, exist_ok=True)
        # Lock the output directory without leaving a lock file in the repository.
        with TemporaryDirectory(dir=history.parent) as temporary:
            lock = os.open(history.parent, os.O_RDONLY)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX)
                workspace = Path(temporary)
                export = args.input_csv
                if export is None:
                    try:
                        from playwright.sync_api import Error as PlaywrightError
                    except ImportError:
                        raise ValueError("Install Playwright or provide an export with --input-csv.") from None
                    export = workspace / "download.csv"
                    try:
                        download_csv(export, args.headless, args.price_range or "5")
                    except PlaywrightError as error:
                        raise ValueError(str(error)) from error
                changed = merge_history(
                    export, history, workspace / "merged.csv",
                    price_range=args.price_range or ("5" if args.input_csv is None else None),
                    require_coverage=args.reconcile or args.audit_only,
                    audit_only=args.audit_only,
                )
            finally:
                os.close(lock)
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(1, f"TSP update failed: {error}\n")
    if not args.audit_only:
        print(f"{'Updated' if changed else 'No changes to'} {history}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

