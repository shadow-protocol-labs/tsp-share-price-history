# TSP Historical Share Prices (CSV)

Historical Thrift Savings Plan (TSP) fund share prices in a public CSV for
spreadsheets, notebooks, and other projects.

**Latest price date:** 2026-12-22 <!-- latest-price-date -->

[Download the CSV](data/tsp-share-price-history.csv?raw=1)

## Example analysis

![Three charts comparing growth of $100, drawdowns, and annualized return and volatility for the five individual TSP funds](charts/tsp-analysis.svg)

This snapshot uses published prices from June 2, 2003 through November 23,
2026. Run the Python example below to plot growth through the latest date in
the CSV.

## Quick start with Google Sheets

Paste this formula into A1 of an empty sheet:

```excel
=IMPORTDATA("https://raw.githubusercontent.com/CAshad0w/tsp-share-price-history/main/data/tsp-share-price-history.csv")
```

[Chart the growth of $100 in Google Sheets](https://cashad0w.github.io/tsp-google-sheets/)

## Quick start with Python

With pandas installed (`python -m pip install pandas`), load the CSV directly from GitHub:

```python
import pandas as pd

url = (
    "https://raw.githubusercontent.com/CAshad0w/tsp-share-price-history/main/"
    "data/tsp-share-price-history.csv"
)
prices = pd.read_csv(url, parse_dates=["Date"])
print(prices[["Date", "C Fund"]].tail())
print("Latest price date", prices["Date"].max().date())
```

To plot how $100 would have grown in each individual fund, install Matplotlib
(`python -m pip install matplotlib`) and run:

```python
import matplotlib.pyplot as plt

funds = ["G Fund", "F Fund", "C Fund", "S Fund", "I Fund"]
share_prices = prices.set_index("Date")[funds]
growth = 100 * share_prices.div(share_prices.iloc[0])
growth.plot(title="Growth of $100 in the five individual TSP funds", ylabel="Value in USD")
plt.tight_layout()
plt.show()
```

## About the data

The CSV has one row per published price date, sorted oldest to newest. `Date`
uses `YYYY-MM-DD`. Fund columns contain share prices in U.S. dollars and cover
the individual and Lifecycle funds included in the source exports. Blank cells
indicate that the dataset has no price for that fund on that date.

This is an independent mirror of exports from the
[official TSP share price history page](https://www.tsp.gov/share-price-history/).
Coverage starts June 2, 2003. The final CSV row gives the latest price date. To
reproduce an analysis, use the CSV from a specific Git commit.

## How updates work

The dataset was seeded with TSP's All Time export. GitHub Actions downloads the
official **All share prices** CSV:

- Daily at 12:17 AM Eastern: five-day update.
- On the first day of each month at 12:37 AM Eastern: rolling 365-day
  reconciliation (one year of published price dates).
- January 2 at 12:57 AM Eastern: annual full-history audit (read-only;
  no publication, with the validated export retained for 30 days).
- On demand: run **TSP share prices** from the Actions tab and choose **365**,
  **5**, or **all**. Manual runs audit the existing dataset and retain the
  validated export as an artifact; they never publish changes.

The annual audit and on-demand full-history audit report missing dates and fund
cells in their logs for manual review, fail on conflicting prices or insufficient
coverage, and verify that the CSV and README are unchanged. Only the daily and
monthly schedules may publish automatically.

Daily and monthly scheduled runs audit the download, then recheck it against the current default
branch before committing. They insert missing published dates or fill missing
fund cells, preserve existing nonblank prices (including equivalent decimal
representations), and reject conflicts, stale or truncated exports, and omissions
of previously published dates within the reconciliation window. Conflicts are
listed in the job log for manual review; no historical value is silently
overwritten. Weekends, holidays, and other non-pricing days are not interpolated.
A failed audit does not change the published CSV or README. The wider ranges
depend on TSP continuing to expose the corresponding export options.

From the repo root on macOS or Linux, merge an official export
with Python 3:

```bash
python3 update_tsp_history.py \
  --input-csv ~/Downloads/tsp-latest.csv \
  --output data/tsp-share-price-history.csv
```

Replace the input path with the location of your download. The manual import
runs without Playwright. For a verified 365-day reconciliation, add
`--range 365 --reconcile` to the command. To check without modifying anything,
use `--range 365 --audit-only` (or `--range all --audit-only` for full history).
Use `python3 -m unittest discover -s tests -v` to run offline integrity tests.

## Verified historical baseline

On December 20, 2026 (Eastern time), a fresh official full-history export was
reconciled against the corrected dataset on commit
[`461e310bb064`](https://github.com/shadow-protocol-labs/tsp-share-price-history/commit/461e310bb06424e2cdec779e59f773a9fe63e45e).

| Evidence | Result |
| --- | --- |
| Price date range | 2003-06-02 through 2026-12-18 |
| Published price dates | 5,880 |
| New dates to recover | 0 |
| Missing fund cells to fill | 0 |
| Conflicting published prices | 0 |
| Offline integrity tests | 10 passed |
| CSV and README unchanged during audit | Passed |
| Git CSV blob SHA | `693fbc1f6facd4806d24e82be564fd9705faf3e3` |

[Successful acceptance run and logs](https://github.com/shadow-protocol-labs/tsp-share-price-history/actions/runs/50700733490)
at test commit `7b2d4f32fb973f04278aa31b10dd1fee6e1eb28e`. The test branch added
only a read-only acceptance workflow to the baseline commit.

[Historical export artifact](https://github.com/shadow-protocol-labs/tsp-share-price-history/actions/runs/50700733490/artifacts/17395644313)
(temporary retention; ZIP SHA-256: `facd98c8c030eceff0e81c1c70b9f23306055745b84d4a15c72270939b5b922c`).

The baseline identifies an immutable dataset snapshot, not a guarantee that
TSP will never revise historical prices. Pin that commit for reproducible
research; review future discrepancies using the audit logs and fresh exports.

## License and data source

The updater script, `update_tsp_history.py`, is licensed under the
[MIT License](LICENSE).

The CSV in `data/` mirrors share prices published by the
[Thrift Savings Plan](https://www.tsp.gov/share-price-history/).
The repository maintainer claims no ownership of the source data.
The MIT License covers the updater script only.

When publishing a price update, stage the refreshed `README.md` together with the historical CSV.

