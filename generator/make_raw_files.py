"""Make the raw daily files: orders from five marketplaces, stock and production.

All data is made up. The same date always gives the same orders, so results
can be repeated. Each daily file also covers the two days before it, the way
portal reports do, so the same order shows up in up to three files and its
status changes on the way (Pending, then Shipped or Cancelled).

    python -m generator.make_raw_files --days 30 --end 2026-12-29
    python -m generator.make_raw_files --break broken_dates
"""
import argparse
import csv
import json
import random
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORTALS = ["amazon", "flipkart", "myntra", "ajio", "blinkit"]
LOOKBACK = 3                      # days covered by each daily file

LINES_PER_DAY = {"amazon": 46, "flipkart": 36, "myntra": 30, "ajio": 14}
PRICE_SHARE = {"amazon": 0.68, "flipkart": 0.62, "myntra": 0.72, "ajio": 0.66, "blinkit": 0.78}
CANCEL_SHARE = {"amazon": 0.07, "flipkart": 0.09, "myntra": 0.06, "ajio": 0.08}
STYLE_WEIGHT = {"DW-TSH": 5, "DW-POLO": 3, "DW-TRK": 4, "DW-HOOD": 6, "DW-SHT": 1, "DW-TNK": 1.5}
SIZE_WEIGHT = {"S": 1.5, "M": 3, "L": 3, "XL": 2}
STATES = ["Maharashtra", "Karnataka", "Delhi", "Punjab", "Tamil Nadu", "Gujarat",
          "Uttar Pradesh", "West Bengal", "Telangana", "Rajasthan"]
LONG_COLOUR = {"BLK": "BLACK", "WHT": "WHITE", "NVY": "NAVY", "OLV": "OLIVE",
               "GRY": "GREY", "MRN": "MAROON", "BLU": "BLUE", "PNK": "PINK"}

# Codes listed years ago under old names. A person linked these by hand.
LEGACY = {
    ("amazon", "DW-TSH-BLK-M"): "OLD-ROUNDNECK-07-M",
    ("amazon", "DW-TSH-BLK-L"): "OLD-ROUNDNECK-07-L",
    ("flipkart", "DW-POLO-NVY-L"): "SKU:COLLAR_TEE_112_L",
    ("myntra", "DW-HOOD-MRN-M"): "FLCWINTER22MRNM",
}
# Codes the pipeline is not supposed to match: a typo and a style nobody added.
NOT_MATCHABLE = {
    ("flipkart", "DW-TRK-GRY-XL"): "SKU:DW_TRK_GYR_XL",
    ("myntra", "DW-JKT-NVY-L"): "DWJKTNVYL",
}


def read_csv(name):
    with open(ROOT / "reference" / name, newline="") as f:
        return list(csv.DictReader(f))


def load_products():
    """Everything that can be sold: single SKUs and combos, with an MRP and a weight."""
    products = []
    mrp = {}
    for r in read_csv("sku_master.csv"):
        mrp[r["sku"]] = int(r["mrp"])
        products.append((r["sku"], int(r["mrp"]), STYLE_WEIGHT[r["style"]] * SIZE_WEIGHT[r["size"]]))
    combos = {}
    for r in read_csv("combo_map.csv"):
        combos.setdefault(r["combo_sku"], []).append((r["component_sku"], int(r["pieces"])))
    for sku, parts in combos.items():
        price = sum(mrp[c] * n for c, n in parts)
        products.append((sku, round(price * 0.92), 1.1 * SIZE_WEIGHT[sku.split("-")[-1]]))
    return products


PRODUCTS = load_products()
ITEM_ID = {sku: str(10480117 + i * 37) for i, (sku, _, _) in enumerate(PRODUCTS)}


def portal_code(portal, sku):
    """The code this portal uses for a product. Every portal writes it its own way."""
    if (portal, sku) in LEGACY:
        return LEGACY[(portal, sku)]
    if (portal, sku) in NOT_MATCHABLE:
        return NOT_MATCHABLE[(portal, sku)]
    n = sum(map(ord, sku))
    if portal == "amazon":
        return [sku, "AZ-" + sku, sku.replace("-", "") + "-FBA", "AZ_" + sku.replace("-", "_")][n % 4]
    if portal == "flipkart":
        code = sku.replace("-", "_")
        if n % 3 == 0:
            parts = code.split("_")
            code = "_".join(LONG_COLOUR.get(p, p) for p in parts)
        return "SKU:" + code
    if portal == "myntra":
        parts = sku.split("-")
        if n % 2:
            parts = [LONG_COLOUR.get(p, p) for p in parts]
        return "".join(parts)
    if portal == "ajio":
        return sku.lower() + (" " if n % 2 else "")
    return ITEM_ID[sku]


def orders_for(portal, day):
    """All orders placed on one day on one portal. Same input, same orders."""
    rnd = random.Random(f"{portal}|{day.isoformat()}")
    weekend = 1.25 if day.weekday() >= 5 else 1.0
    count = round(LINES_PER_DAY[portal] * weekend * rnd.uniform(0.85, 1.15))
    weights = [w for _, _, w in PRODUCTS]
    orders, seq = [], 0
    while seq < count:
        when = datetime(day.year, day.month, day.day) + timedelta(minutes=rnd.randint(0, 1439))
        order_id = f"{portal[:2].upper()}{day:%y%m%d}{rnd.randint(100000, 999999)}"
        cancelled = rnd.random() < CANCEL_SHARE[portal]
        state = rnd.choice(STATES)
        for _ in range(1 if rnd.random() < 0.9 else 2):
            sku, mrp, _w = rnd.choices(PRODUCTS, weights)[0]
            qty = 1 if portal == "myntra" or rnd.random() < 0.93 else 2
            unit = round(mrp * PRICE_SHARE[portal] * rnd.uniform(0.94, 1.06))
            seq += 1
            orders.append(dict(order_id=order_id, line_id=f"{day:%y%m%d}{PORTALS.index(portal)}{seq:04d}",
                               when=when, sku=sku, qty=qty, unit=unit, cancelled=cancelled,
                               discount=30 if rnd.random() < 0.2 else 0, state=state))
    if portal == "myntra" and day.day % 6 == 0:      # a style nobody added to the master
        orders.append(dict(order_id=f"MY{day:%y%m%d}000001", line_id=f"{day:%y%m%d}2{seq + 1:04d}",
                           when=datetime(day.year, day.month, day.day, 13, 5), sku="DW-JKT-NVY-L", qty=1,
                           unit=1439, cancelled=False, discount=0, state="Punjab"))
    return sorted(orders, key=lambda o: o["when"])


def stage(order, file_day):
    """Pending on the first day, then Shipped or Cancelled in the later files."""
    age = (file_day - order["when"].date()).days
    if age == 0:
        return "new"
    return "cancelled" if order["cancelled"] else "sent"


def window(file_day):
    return [file_day - timedelta(days=d) for d in range(LOOKBACK - 1, -1, -1)]


def write_rows(path, header, rows, delimiter=","):
    with open(path, "w", newline="") as f:
        w = csv.writer(f, delimiter=delimiter, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def make_amazon(path, file_day):
    names = {"new": "Pending", "sent": "Shipped", "cancelled": "Cancelled"}
    rows = []
    for day in window(file_day):
        for o in orders_for("amazon", day):
            utc = o["when"] - timedelta(minutes=330)
            s = stage(o, file_day)
            rows.append([o["order_id"], o["line_id"], f"{utc:%Y-%m-%dT%H:%M:%S}+00:00", names[s],
                         "Amazon.in", portal_code("amazon", o["sku"]), o["qty"], "INR",
                         f"{o['unit'] * o['qty']:.2f}", f"-{o['discount']:.2f}" if o["discount"] else "",
                         o["state"].upper()])
    write_rows(path, ["amazon-order-id", "order-item-id", "purchase-date", "order-status", "sales-channel",
                      "sku", "quantity", "currency", "item-price", "item-promotion-discount", "ship-state"],
               rows, delimiter="\t")


def make_flipkart(path, file_day):
    names = {"new": "APPROVED", "sent": "DELIVERED", "cancelled": "CANCELLED"}
    rows = []
    for day in window(file_day):
        for o in orders_for("flipkart", day):
            s = stage(o, file_day)
            rows.append([o["order_id"], "'" + o["line_id"], f"{o['when']:%d-%b-%Y %H:%M}", names[s],
                         f'"""{portal_code("flipkart", o["sku"])}"""', o["qty"], o["unit"], o["state"]])
    write_rows(path, ["order_id", "order_item_id", "order_date", "order_item_status", "sku", "quantity",
                      "selling_price_per_item", "state"], rows)


def make_myntra(path, file_day):
    names = {"new": "WP", "sent": "C", "cancelled": "F"}
    rows = []
    for day in window(file_day):
        for o in orders_for("myntra", day):
            s = stage(o, file_day)
            rows.append([o["order_id"], o["line_id"], f"{o['when']:%Y-%m-%d %H:%M:%S}.0",
                         portal_code("myntra", o["sku"]), f"{o['unit']:.1f}", names[s], o["state"]])
    write_rows(path, ["order release id", "order line id", "created on", "seller sku code", "final amount",
                      "order status", "state"], rows)


def make_ajio(path, file_day):
    names = {"new": "New", "sent": "Dispatched", "cancelled": "Cancelled"}
    orders = {}
    for day in window(file_day):
        for o in orders_for("ajio", day):
            head = orders.setdefault(o["order_id"], {
                "orderNo": o["order_id"], "orderDate": f"{o['when']:%Y/%m/%d %H:%M}",
                "orderStatus": names[stage(o, file_day)], "shipTo": {"state": o["state"]}, "items": []})
            head["items"].append({"lineNo": o["line_id"], "sellerSku": portal_code("ajio", o["sku"]),
                                  "qty": o["qty"], "lineTotal": o["unit"] * o["qty"]})
    path.write_text(json.dumps({"exportedFor": file_day.isoformat(), "orders": list(orders.values())}, indent=1))


def make_blinkit(path, file_day):
    rows = []
    for day in window(file_day):
        rnd = random.Random(f"blinkit|{day.isoformat()}")
        picks = {}
        for sku, mrp, _w in rnd.choices(PRODUCTS, [w for _, _, w in PRODUCTS], k=rnd.randint(16, 24)):
            picks[sku] = (picks.get(sku, (0, mrp))[0] + rnd.randint(1, 3), mrp)
        for sku, (qty, mrp) in sorted(picks.items()):
            rows.append([f"{day:%d/%m/%Y}", ITEM_ID[sku], qty,
                         round(qty * mrp * PRICE_SHARE["blinkit"])])
    write_rows(path, ["date", "item_id", "qty_sold", "gross_bill_amount"], rows)


# -------------------------------------------------------- stock and production
SKUS = [r for r in read_csv("sku_master.csv")]


def expected_per_day():
    """Rough pieces a day per single SKU, combos included. Only used to size the stock."""
    pieces_a_day = sum(LINES_PER_DAY.values()) * 1.12 + 40
    total = sum(w for _, _, w in PRODUCTS)
    rate = {}
    combos = {}
    for r in read_csv("combo_map.csv"):
        combos.setdefault(r["combo_sku"], []).append((r["component_sku"], int(r["pieces"])))
    for sku, _, w in PRODUCTS:
        for part, n in combos.get(sku, [(sku, 1)]):
            rate[part] = rate.get(part, 0) + pieces_a_day * w / total * n
    return rate


RATE = expected_per_day()


def stock_cycle(sku, day):
    """Stock runs down to zero, a production lot comes in, and it starts again.

    Returns stock today, the size of the next lot, and the days left in the cycle.
    """
    rnd = random.Random(f"cycle|{sku}")
    full = rnd.choice([24, 32, 40, 48, 60, 95])           # days of cover right after a lot comes in
    position = (day.toordinal() + rnd.randint(0, full)) % full
    left = full - 1 - position
    lot = max(20, round(RATE[sku] * full / 10) * 10)
    return round(lot * left / (full - 1)), lot, left


def make_stock(path, file_day):
    rows = []
    for r in SKUS:
        stock, _, _ = stock_cycle(r["sku"], file_day)
        damaged = random.Random(f"damaged|{r['sku']}|{file_day:%Y%m}").choice([0, 0, 0, 1, 2, 4])
        rows.append([r["sku"], stock, damaged])
    write_rows(path, ["sku", "available_qty", "damaged_qty"], rows)


def make_production(path, file_day):
    rows = []
    for i, r in enumerate(SKUS):
        rnd = random.Random(f"po|{r['sku']}")
        _, lot, left = stock_cycle(r["sku"], file_day)
        number = f"PO-{2600 + i}"
        kind = rnd.random()
        if kind < 0.45 and left <= 12:                      # next lot already issued, partly received
            received = round(lot * 0.3 / 10) * 10 if left <= 3 else 0
            rows.append([number, r["sku"], lot, received, "Open"])
        elif kind > 0.86:                                   # issued although there is plenty of stock
            rows.append([number, r["sku"], lot, 0, "Open"])
        elif 0.45 <= kind < 0.6:
            rows.append([number, r["sku"], lot, lot, "Closed"])
        elif 0.6 <= kind < 0.66:
            rows.append([number, r["sku"], lot, 0, "Cancelled"])
    write_rows(path, ["po_no", "sku", "issued_qty", "received_qty", "status"], rows)


MAKERS = {"amazon": (make_amazon, "txt"), "flipkart": (make_flipkart, "csv"), "myntra": (make_myntra, "csv"),
          "ajio": (make_ajio, "json"), "blinkit": (make_blinkit, "csv"),
          "stock": (make_stock, "csv"), "production": (make_production, "csv")}


def make_files(folder, end, days, portals=tuple(MAKERS)):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for back in range(days - 1, -1, -1):
        file_day = end - timedelta(days=back)
        for portal in portals:
            maker, ext = MAKERS[portal]
            path = folder / f"{portal}_{file_day.isoformat()}.{ext}"
            maker(path, file_day)
            paths.append(path)
    return paths


# ---------------------------------------------------------------- breaking it
def break_files(folder, end, how):
    """Damage the newest files the way it happens in real life."""
    folder = Path(folder)
    newest = {p: folder / f"{p}_{end.isoformat()}.{MAKERS[p][1]}" for p in MAKERS}
    if how == "missing_stock":
        newest["stock"].unlink()
        return f"deleted {newest['stock'].name}"
    if how == "missing_file":
        newest["flipkart"].unlink()
        return f"deleted {newest['flipkart'].name}"
    if how == "broken_dates":
        # Opening a CSV in Excel and saving it turns "2026-12-29 14:37:19.0" into "37:19.0"
        path = newest["myntra"]
        rows = list(csv.reader(path.open(newline="")))
        for r in rows[1:]:
            r[2] = r[2][-7:]
        write_rows(path, rows[0], rows[1:])
        return f"re-saved {path.name} the way Excel does, so its dates are cut"
    if how == "new_status":
        path = newest["ajio"]
        path.write_text(path.read_text().replace('"New"', '"On Hold"', 3))
        return f"added a status nobody has seen before to {path.name}"
    if how == "same_file_twice":
        copy = folder / f"amazon_{end.isoformat()} (1).txt"
        copy.write_bytes(newest["amazon"].read_bytes())
        return f"downloaded {newest['amazon'].name} a second time"
    raise ValueError(how)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--landing", default="landing")
    ap.add_argument("--end", type=date.fromisoformat, default=date(2026, 12, 29), help="last file date")
    ap.add_argument("--days", type=int, default=30, help="how many days of files to make")
    ap.add_argument("--break", dest="how", choices=["missing_file", "missing_stock", "broken_dates", "new_status",
                                                  "same_file_twice"],
                    help="damage the newest files instead of making new ones")
    a = ap.parse_args()
    if a.how:
        print(break_files(a.landing, a.end, a.how))
        return
    paths = make_files(a.landing, a.end, a.days)
    print(f"{len(paths)} raw files in {a.landing}/ for {a.days} days up to {a.end}")


if __name__ == "__main__":
    main()
