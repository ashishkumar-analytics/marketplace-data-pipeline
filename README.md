# 🔄 Marketplace Data Pipeline

[![Daily pipeline](https://github.com/ashishkumar-analytics/marketplace-data-pipeline/actions/workflows/daily.yml/badge.svg)](https://github.com/ashishkumar-analytics/marketplace-data-pipeline/actions/workflows/daily.yml)
[![Tests](https://github.com/ashishkumar-analytics/marketplace-data-pipeline/actions/workflows/tests.yml/badge.svg)](https://github.com/ashishkumar-analytics/marketplace-data-pipeline/actions/workflows/tests.yml)

**Five marketplaces send five different order reports every day. This pipeline turns them into one clean sales table, works out how many pieces to produce, and publishes only if its checks pass.**

A fashion brand on Amazon, Flipkart, Myntra, Ajio and Blinkit gets files in different formats, with different SKU codes for the same product. Each file also repeats the last few days. Add them up as they are and sales come out almost three times too high, and the factory gets asked for far too many pieces.

Built with **Python, SQL, DuckDB and GitHub Actions**. No server or paid tools needed.

> The data is **synthetic**, for a made-up brand called "DemoWear". The problems it solves come from the reporting I do for real fashion brands.

![How the pipeline works](docs/flow.png)

---

## 🧩 The problems it solves

| Problem in the raw files | What the pipeline does |
|---|---|
| Every portal writes the same SKU its own way | Links each code to **one master SKU**, and never guesses |
| Daily files overlap, so one order comes in up to 3 files | Keeps the **newest version** of each order line |
| An order is Pending today and Cancelled tomorrow | The status updates by itself when the next file arrives |
| Somebody loads the same file twice | Recognises the content, even under another file name, and skips it |
| A combo is one line but two or three pieces in stock | Splits it into pieces and shares the amount by MRP |
| Amazon times are in UTC | Converts to Indian time, so a 1:30 AM order lands on the right day |
| Flipkart gives the price per piece, the others per line | Set once per portal in the config |
| A CSV was opened in Excel and its dates got cut to `39:00.0` | Rejects the file and says what to do |
| One portal's file didn't come today | **Stops publishing**, so dashboards never show a false drop in sales |

---

## 📊 Sample run

30 days of files, 210 in total:

```
FILES     210 new, 0 already loaded, 0 rejected
ORDERS    13,747 raw rows -> 4,900 order lines (8,847 were repeats)

SKU MATCHING
  rule        219 codes   3,872 lines   79.0%
  link         63 codes     677 lines   13.8%
  exact        15 codes     320 lines    6.5%
  unmatched     2 codes      31 lines    0.6%

CHECKS
  ok    missing days
  ok    rejected files
  ok    unknown status
  ok    no line lost or doubled
  ok    combo money adds up
  ok    bad numbers
  ok    too many unmatched
  warn  unmatched codes
          Flipkart SKU:DW_TRK_GYR_XL (26 lines), closest is DW-TRK-GRY-XL
          Myntra DWJKTNVYL (5 lines), nothing close: new style?
  ok    unreadable dates
  ok    sudden drop
  ok    stock or production file missing
  ok    sku without stock row
  ok    impossible stock or production
  ok    unknown sku in stock or production
  ok    stock file not refreshed

STOCK STATUS
  Out of stock    1 SKU        0 pcs
  Under 7 days    3 SKUs      18 pcs
  Low             6 SKUs     258 pcs
  Healthy        28 SKUs   3,748 pcs
  Excess         10 SKUs   2,132 pcs

PRODUCTION PLAN  30 SKUs, 2,067 pieces to produce
  #1   DW-SHT-BLK-S     Out of stock  sells  1.83 a day  stock    0  in production    0  -> make 99
  #2   DW-POLO-NVY-S    Under 7 days  sells  1.63 a day  stock    7  in production    0  -> make 67
  #3   DW-TRK-BLK-S     Low           sells  2.87 a day  stock   23  in production    0  -> make 81
  #4   DW-POLO-OLV-M    Low           sells  4.27 a day  stock   47  in production    0  -> make 145
  #5   DW-TNK-PNK-L     Low           sells  1.93 a day  stock   25  in production    0  -> make 80

OPEN ORDERS TO LOOK AT
  PO-2647  DW-TNK-WHT-XL      30 pcs  stock for only 2.4 days: receive this first
  PO-2635  DW-SHT-BLK-XL      90 pcs  stock for only 2.7 days: receive this first
  PO-2628  DW-HOOD-BLK-S     280 pcs  49 days of stock already: reduce or delay

PUBLISHED: sales tables and the production plan are updated.
```

- **Only 6.5% of lines use the master SKU as it is.** A plain VLOOKUP would miss the rest. Cleaning rules and hand-approved links bring it to 99.4%.
- **The two unmatched codes are left for a person.** One is a typo (`GYR` for `GRY`), the other a style nobody added to the master. Their sales still count in the portal totals, under `UNMATCHED`, but not in the production plan until someone links them.

---

## 🏭 The production calculation

```
sold per day   = pieces sold in the last 30 days / 30        (combos split, cancelled orders out)
target stock   = sold per day x season factor x 45 days      (rounded up)
produce        = target stock - in stock - in production     (never below 0)
```

- **In production** means pieces issued but not yet received, from open orders only.
- **Season factor** is 1.2 for summer styles and 0.8 for winter styles, because the plan looks ahead to spring.
- **Priority** goes to the SKU that runs out first, counting what is already in production. If two are equal, the faster seller comes first.
- All settings are in [`config/production.yml`](config/production.yml).

**Example, the first SKU on the plan.** `DW-SHT-BLK-S` sold 55 pieces in 30 days, or 1.83 a day. It's a summer style, so the target is 1.83 × 1.2 × 45 = 99 pieces. Nothing is in stock or in production, so the plan says **make 99**.

**Why combos matter here.** 40 of those 55 pieces were sold inside a 3-piece combo. Counting only the single listing would give 15 pieces sold and a plan of **27 instead of 99**.

The plan also lists open orders that need a decision: orders to receive first because stock is nearly gone, and orders to reduce because there is already too much.

---

## 🛑 When something is wrong

The next day, Flipkart's file is missing:

```
CHECKS
  BLOCK missing days
          Flipkart has no sales on 30 Dec

NOT PUBLISHED: a check failed. All tables still show the last good run.
```

If only the stock file is missing, the sales are still right, so they go out and just the plan waits:

```
CHECKS
  BLOCK PLAN stock or production file missing
          Stock file for 30 Dec is missing (newest is 29 Dec)

PARTLY PUBLISHED: sales tables are updated. The production plan still shows the last good run.
```

In both cases the command ends with an error, so the GitHub run turns red. When the file arrives, the next run loads it and publishes.

Try it yourself: on the **Actions** tab, open *Daily pipeline*, click *Run workflow* and choose how to damage the files (works in your own fork). Or do it on your PC, as shown below.

---

## 🚀 Run it

```bash
git clone https://github.com/ashishkumar-analytics/marketplace-data-pipeline.git
cd marketplace-data-pipeline
pip install -r requirements.txt

python -m generator.make_raw_files      # make 30 days of raw files in landing/
python -m pipeline.run                  # read, match, build, plan, check, publish
python -m pipeline.run                  # again: nothing is loaded twice
pytest -q                               # 61 tests
```

Add one more day and damage it:

```bash
python -m generator.make_raw_files --days 1 --end 2026-12-30
python -m generator.make_raw_files --end 2026-12-30 --break missing_file
python -m pipeline.run
```

`--break` also takes `missing_stock`, `broken_dates`, `new_status` and `same_file_twice`.

The published tables are CSV files in [`output/`](output/), ready for Power BI or Excel. The full database is `warehouse.duckdb`. [`samples/`](samples/) has one raw file of each kind if you only want to look.

---

## 💡 Design decisions

**A wrong match is worse than no match.** A wrong SKU link moves sales to another product, and nobody notices. So a code is linked only if a person approved it, it's identical, or cleaning it (prefixes, separators, letter case, long colour names) leaves exactly one possible SKU. The closest SKU is shown as a suggestion and never applied.

**Newest file, not last loaded.** Order versions are ranked by the date of the file. If an old file arrives late, it can't turn a Cancelled order back into Pending.

**Raw data is never changed.** Every row is kept with its file and row number. The clean tables are rebuilt from raw on every run, so fixing a rule also fixes the past. At this size the rebuild takes under a second. With millions of rows I would rebuild only the days that changed.

**Check first, then publish.** Results are built in a separate `build` schema. Only when no blocking check fails are they copied to `mart`, all in one transaction. Checks on stock and production hold back only the plan.

**No stock row is not zero stock.** If a SKU is left out of the stock file, reading it as zero would plan a full lot for nothing. The plan stops instead.

**Block or warn.** A missing day or an unknown status makes the numbers wrong, so it blocks. A few unmatched codes are normal, so they warn, up to 3% of a portal's lines.

**A new portal is a config block.** Columns, date format, statuses and SKU prefixes are in [`config/portals.yml`](config/portals.yml).

---

## ✅ Checks

Each check is one SQL file in [`sql/checks/`](sql/checks/) that returns a row for every problem it finds.

| Check | If it fails |
|---|---|
| Missing days for any portal | Block |
| Unknown order status | Block |
| Lines lost or doubled between raw and clean | Block |
| Combo parts don't add up to the amount paid | Block |
| Zero quantity, or an empty or negative amount | Block |
| More than 3% of a portal's lines unmatched | Block |
| Stock or production file for the day is missing | Block the plan |
| A SKU has no row in the stock file | Block the plan |
| Negative stock, or more received than issued | Block the plan |
| Rejected files | Warn |
| Unmatched codes, with the closest SKU | Warn |
| Rows with an unreadable date | Warn |
| Less than half the usual lines on the last day | Warn |
| Stock or production has a SKU that isn't in the master | Warn |
| Stock file is the same as the day before, so probably not refreshed | Warn |

## 🧪 Tests

61 tests. The data generator knows the true SKU behind every code, so matching is checked against an answer key. Net sales and the full 48-SKU production plan are recounted from the raw data in plain Python and must match exactly. Small hand-made cases cover every limit, like exactly 7, 15 and 45 days of stock. Other tests damage files on purpose, or crash the load halfway, and check that the last good numbers survive.

Building it turned up two real bugs, and both now have a test:
- When **every** file from one portal was rejected, that portal had no first day to count from. The missing-days check passed, and the run was published without it.
- A production file that hadn't changed since the day before was skipped as "already loaded", so the plan would have called it missing. Files are now recognised by date and content together.

---

## 🗃️ Published tables

| Table | One row per | Columns |
|---|---|---|
| `daily_sales` | day × portal × SKU | style, colour, size, category, pieces, net sales, order lines |
| `portal_summary` | portal | order lines, pieces, net sales, share, cancelled %, matched % |
| `unmatched_codes` | portal code | suggestion, order lines, amount, last sold |
| `production_plan` | SKU | priority, stock status, sold per day, in stock, days left, in production, target, pieces to produce |
| `open_orders_to_check` | production order | pending pieces, days left, suggestion |

## 🗂️ Project structure

```
marketplace-data-pipeline/
├── .github/workflows/
│   ├── daily.yml            # runs every morning, 7:17 AM India time
│   └── tests.yml
├── config/
│   ├── portals.yml          # how to read each portal
│   └── production.yml       # cover days, season factors, limits
├── reference/               # SKU master, combos, approved links, colour words
├── generator/               # makes (and damages) the raw files
├── pipeline/
│   ├── read.py              # step 1: files to raw rows
│   ├── match.py             # step 2: portal code to master SKU
│   └── run.py               # runs all steps and prints the report
├── sql/
│   ├── 01_tables.sql
│   ├── 02_core.sql          # step 3: newest version, combos to pieces
│   ├── 03_build_marts.sql
│   ├── 04_production.sql    # step 4: how many pieces to make
│   └── checks/              # step 5
├── samples/                 # one raw file of each kind
├── output/                  # published tables
└── tests/
```

## 🛣️ Next steps

- [ ] Download real reports through the portal APIs (Amazon SP-API first)
- [ ] Load returns, count them on the original order date, and take restocked pieces off the plan
- [ ] Leave out days when a SKU had no stock, so its sales pace isn't too low
- [ ] Move the warehouse to BigQuery
- [ ] Rebuild only the days that changed

## 🔒 Data note

All files are **synthetic**, made by `generator/make_raw_files.py`. The layouts are simplified versions of what portals send. In the daily GitHub run, the generator stands in for the download step. No real company or customer data is included.

## 👤 Author

**Ashish Kumar**, Senior Data Analyst (e-commerce analytics)
[GitHub](https://github.com/ashishkumar-analytics) · [Email](mailto:ak8538376@gmail.com)
