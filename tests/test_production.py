"""The production plan: the formula on small hand-made cases, then a full recount from the generator."""
import csv
import math
from collections import Counter
from datetime import date, timedelta

import duckdb
import pytest

from conftest import END, problems
from generator.make_raw_files import break_files, orders_for, read_csv
from pipeline.read import load_plan_settings, load_portals
from pipeline.run import load_lookups, sql

DAY = date(2026, 12, 29)


def plan_for(sku, sold, stock, orders=(), days=30, on_first_day=0):
    """Plan for one SKU that sold `sold` pieces over `days` days. orders = (issued, received, status)."""
    con = duckdb.connect()
    sql(con, "01_tables.sql")
    load_lookups(con, load_portals(), load_plan_settings(), "reference")
    con.execute("SET VARIABLE as_of = CAST(? AS DATE)", [DAY])
    con.execute("CREATE TABLE core.product_lines (order_date DATE, status TEXT, master_sku TEXT, pieces INT, "
                "from_combo BOOLEAN)")
    first = DAY - timedelta(days=days - 1)
    con.executemany("INSERT INTO core.product_lines VALUES (?, ?, ?, ?, ?)",
                    [(first, "Shipped", "DW-TSH-WHT-S", 1, False), (DAY, "Shipped", sku, sold, False),
                     (first, "Shipped", sku, on_first_day, False), (DAY, "Cancelled", sku, 500, False)])
    for i, kind in enumerate(["Stock", "Production"], start=1):
        con.execute("INSERT INTO raw.files (file_id, file_name, portal, file_date, fingerprint, row_count, status, "
                    "run_id) VALUES (?, ?, ?, ?, 'x', 1, 'loaded', 1)", [i, kind, kind, DAY])
    con.execute("INSERT INTO raw.stock VALUES (1, 1, ?, ?, 9)", [sku, stock])
    for n, (issued, received, status) in enumerate(orders, start=1):
        con.execute("INSERT INTO raw.production_orders VALUES (2, ?, ?, ?, ?, ?, ?)",
                    [n, f"PO-{n}", sku, issued, received, status])
    sql(con, "04_production.sql")
    row = con.execute("SELECT * FROM build.production_plan WHERE sku = ?", [sku])
    out = dict(zip([d[0] for d in row.description], row.fetchone()))
    out["to_check"] = con.execute("SELECT po_no, suggestion FROM build.open_orders_to_check").fetchall()
    return out


def test_the_formula():
    # 60 pieces in 30 days = 2 a day. 2 x 45 days = 90. Minus 20 in stock, minus 30 in production = 40.
    p = plan_for("DW-POLO-NVY-M", sold=60, stock=20, orders=[(50, 20, "Open")])
    assert (p["sold_per_day"], p["target_stock"], p["in_production"], p["produce"]) == (2, 90, 30, 40)
    assert (p["days_left"], p["days_with_production"]) == (10, 25)


@pytest.mark.parametrize("sku, target", [
    ("DW-POLO-NVY-M", 90),        # all year       x 1.0
    ("DW-SHT-BLK-M", 108),        # summer style   x 1.2
    ("DW-HOOD-BLK-M", 72),        # winter style   x 0.8
])
def test_the_season_changes_the_target(sku, target):
    assert plan_for(sku, sold=60, stock=0)["target_stock"] == target


def test_part_pieces_round_up_but_tiny_float_errors_do_not():
    assert plan_for("DW-POLO-NVY-M", sold=1, stock=0)["target_stock"] == 2       # 1.5 -> 2
    assert plan_for("DW-HOOD-BLK-M", sold=90, stock=0)["target_stock"] == 108    # 3 x 0.8 x 45 = 108.00000000000001


@pytest.mark.parametrize("stock, status", [
    (0, "Out of stock"), (13, "Under 7 days"), (14, "Low"), (29, "Low"), (30, "Healthy"), (90, "Healthy"),
    (91, "Excess"),
])
def test_stock_status_at_every_limit(stock, status):
    assert plan_for("DW-POLO-NVY-M", sold=60, stock=stock)["stock_status"] == status


def test_no_sales_means_nothing_to_produce():
    p = plan_for("DW-POLO-NVY-M", sold=0, stock=40, orders=[(100, 0, "Open")])
    assert (p["stock_status"], p["produce"], p["priority"]) == ("No sales", 0, None)
    assert p["to_check"] == [("PO-1", "no sales: hold or cancel")]


def test_closed_and_cancelled_orders_are_not_counted():
    p = plan_for("DW-POLO-NVY-M", sold=60, stock=0, orders=[(100, 0, "Cancelled"), (100, 60, "Closed")])
    assert (p["in_production"], p["produce"]) == (0, 90)


def test_enough_stock_never_gives_a_negative_number():
    assert plan_for("DW-POLO-NVY-M", sold=60, stock=500)["produce"] == 0


def test_a_short_history_uses_the_days_it_has():
    assert plan_for("DW-POLO-NVY-M", sold=20, stock=0, days=10)["sold_per_day"] == 2


def test_the_window_is_exactly_30_days():
    p = plan_for("DW-POLO-NVY-M", sold=60, stock=0, days=31, on_first_day=900)     # sold 30 days before the report date
    assert p["sold_pieces"] == 60
    p = plan_for("DW-POLO-NVY-M", sold=60, stock=0, days=30, on_first_day=900)     # sold 29 days before
    assert p["sold_pieces"] == 960


def test_open_orders_get_the_right_advice():
    low = plan_for("DW-POLO-NVY-M", sold=60, stock=6, orders=[(90, 0, "Open")])
    much = plan_for("DW-POLO-NVY-M", sold=60, stock=200, orders=[(90, 0, "Open")])
    assert low["to_check"] == [("PO-1", "stock for only 3.0 days: receive this first")]
    assert much["to_check"] == [("PO-1", "100 days of stock already: reduce or delay")]


# ------------------------------------------------------------- the whole pipeline
def test_the_full_plan_matches_a_recount_from_the_raw_files(lab):
    """Count pieces, stock and production again in plain Python and compare every SKU."""
    lab.files(days=5)
    assert lab.run().plan_published
    parts = {}
    for r in read_csv("combo_map.csv"):
        parts.setdefault(r["combo_sku"], []).append((r["component_sku"], int(r["pieces"])))
    days = [END - timedelta(days=d) for d in range(7)]                 # 5 files, 3 days in each
    sold = Counter()
    for day in days:
        for portal in ["amazon", "flipkart", "myntra", "ajio"]:
            for o in orders_for(portal, day):
                unmatched = (portal, o["sku"]) == ("flipkart", "DW-TRK-GRY-XL")
                if not unmatched and not (o["cancelled"] and day != END):
                    for sku, n in parts.get(o["sku"], [(o["sku"], 1)]):
                        sold[sku] += n * o["qty"]
    links = {r["portal_code"]: r["master_sku"] for r in read_csv("listing_links.csv") if r["portal"] == "Blinkit"}
    seen = set()
    for path in sorted(lab.landing.glob("blinkit_*.csv")):
        for r in csv.DictReader(path.open()):
            if (r["date"], r["item_id"]) not in seen:
                seen.add((r["date"], r["item_id"]))
                item = links[r["item_id"]]
                for sku, n in parts.get(item, [(item, 1)]):
                    sold[sku] += n * int(r["qty_sold"])
    stock = {r["sku"]: int(r["available_qty"]) for r in csv.DictReader((lab.landing / f"stock_{END}.csv").open())}
    wip = Counter()
    for r in csv.DictReader((lab.landing / f"production_{END}.csv").open()):
        if r["status"] == "Open":
            wip[r["sku"]] += int(r["issued_qty"]) - int(r["received_qty"])
    factor = {"All": 10, "Summer": 12, "Winter": 8}
    want = {}
    for r in read_csv("sku_master.csv"):
        sku = r["sku"]
        target = math.ceil(sold[sku] * factor[r["season"]] * 45 / (7 * 10) - 1e-9)
        want[sku] = (sold[sku], max(0, target - stock[sku] - wip[sku]))
    got = {sku: (int(n), make) for sku, n, make in lab.ask("SELECT sku, sold_pieces, produce FROM mart.production_plan")}
    assert got == want and len(got) == 48


def test_a_missing_stock_file_holds_the_plan_but_not_the_sales(lab):
    lab.files()
    lab.run()
    plan = lab.ask("SELECT * FROM mart.production_plan ORDER BY sku")
    lab.files(days=1, end=END + timedelta(days=1))
    break_files(lab.landing, END + timedelta(days=1), "missing_stock")
    r = lab.run()
    assert r.published and not r.plan_published
    assert problems(r, "stock or production file missing") == ["Stock file for 30 Dec is missing (newest is 29 Dec)"]
    assert lab.ask("SELECT * FROM mart.production_plan ORDER BY sku") == plan
    assert lab.one("SELECT max(order_date) FROM mart.daily_sales") == END + timedelta(days=1)


def test_bad_sales_hold_the_plan_too(lab):
    lab.files()
    break_files(lab.landing, END, "missing_file")
    r = lab.run()
    assert not r.published and not r.plan_published


def test_a_sku_left_out_of_the_stock_file_is_not_treated_as_zero(lab):
    lab.files()
    path = lab.landing / f"stock_{END}.csv"
    path.write_text("\n".join(x for x in path.read_text().splitlines() if "DW-TSH-BLK-M" not in x) + "\n")
    r = lab.run()
    assert problems(r, "sku without stock row") == ["DW-TSH-BLK-M is not in the stock file"]
    assert not r.plan_published


def test_the_same_production_file_two_days_in_a_row_is_fine_but_stock_is_reported(lab):
    lab.files()
    for name in ["stock", "production"]:
        old, new = lab.landing / f"{name}_{END - timedelta(days=1)}.csv", lab.landing / f"{name}_{END}.csv"
        new.write_bytes(old.read_bytes())
    r = lab.run()
    assert r.new == 28 and r.plan_published
    assert problems(r, "stock file not refreshed") == ["Stock file for 29 Dec is the same as the one for 28 Dec"]


def test_a_word_in_a_number_column_rejects_the_stock_file(lab):
    lab.files()
    path = lab.landing / f"stock_{END}.csv"
    lines = path.read_text().splitlines()
    lines[3] = lines[3].split(",")[0] + ",#N/A,0"
    path.write_text("\n".join(lines) + "\n")
    r = lab.run()
    assert r.rejected == [(path.name, 'row 3: available_qty is "#N/A", not a number')]
    assert r.published and not r.plan_published
