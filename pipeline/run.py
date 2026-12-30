"""Run the pipeline: read new files, match SKUs, rebuild, plan production, check, publish.

    python -m pipeline.run
    python -m pipeline.run --as-of 2026-12-29 --report report.md

Safe to run again at any time: files that were already loaded are skipped.
The exit code is 1 when a check blocks publishing, so a scheduler notices.
"""
import argparse
import csv
import sys
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import duckdb

from pipeline.match import Matcher
from pipeline.read import (BadFile, ROOT, file_date, fingerprint, load_plan_settings, load_portals, portal_of,
                           read_file, read_plain_file)

SALES_TABLES = ["daily_sales", "portal_summary", "unmatched_codes"]
PLAN_TABLES = ["production_plan", "open_orders_to_check"]


@dataclass
class Result:
    run_id: int = 0
    as_of: date | None = None
    new: int = 0
    skipped: int = 0
    rejected: list = field(default_factory=list)
    ignored: list = field(default_factory=list)
    raw_rows_new: int = 0
    raw_rows: int = 0
    order_lines: int = 0
    methods: list = field(default_factory=list)
    checks: list = field(default_factory=list)      # (name, severity, [problems])
    summary: list = field(default_factory=list)
    stock: list = field(default_factory=list)
    plan: list = field(default_factory=list)
    review: list = field(default_factory=list)
    plan_totals: tuple = (0, 0)
    published: bool = False                         # sales tables
    plan_published: bool = False                    # production plan
    seconds: float = 0.0


def sql(con, name):
    con.execute((ROOT / "sql" / name).read_text())


def load_lookups(con, portals, plan, folder):
    for name in ["sku_master", "combo_map"]:
        con.execute(f"CREATE OR REPLACE TABLE ref.{name} AS SELECT * FROM read_csv(?, header = true)",
                    [str(Path(folder) / f"{name}.csv")])
    con.execute("CREATE OR REPLACE TABLE ref.portals (portal TEXT)")
    con.executemany("INSERT INTO ref.portals VALUES (?)", [(p,) for p in portals])
    con.execute("CREATE OR REPLACE TABLE ref.statuses (portal TEXT, status_text TEXT, status TEXT)")
    con.executemany("INSERT INTO ref.statuses VALUES (?, ?, ?)",
                    [(p, k, v) for p, cfg in portals.items() for k, v in cfg["statuses"].items()])
    con.execute("CREATE OR REPLACE TABLE ref.plan_settings AS SELECT ?::INT AS velocity_days, ?::INT AS cover_days, "
                "?::INT AS low_days, ?::INT AS critical_days",
                [plan[k] for k in ("velocity_days", "cover_days", "low_days", "critical_days")])
    con.execute("CREATE OR REPLACE TABLE ref.season_factor (season TEXT, factor DOUBLE)")
    con.executemany("INSERT INTO ref.season_factor VALUES (?, ?)", list(plan["season_factor"].items()))


def load_files(con, landing, portals, plan_files, res):
    """Load every file whose content hasn't been loaded before.

    Rejected files are tried again on every run, because the fix may be in
    config/portals.yml and not in the file.
    """
    con.execute("DELETE FROM raw.files WHERE status = 'rejected'")
    seen = set(con.execute("SELECT portal, file_date, fingerprint FROM raw.files").fetchall())
    for path in sorted(Path(landing).iterdir()):
        portal, day = portal_of(path.name, portals | plan_files), file_date(path.name)
        if not portal or not day:
            res.ignored.append(path.name)
            continue
        mark = fingerprint(path)
        if (portal, day, mark) in seen:
            res.skipped += 1
            continue
        seen.add((portal, day, mark))
        try:
            rows = read_file(path, portals[portal]) if portal in portals else read_plain_file(path, plan_files[portal])
            status, reason = "loaded", None
        except BadFile as e:
            rows, status, reason = [], "rejected", str(e)
            res.rejected.append((path.name, reason))
        # The file and its rows go in together. If the run dies halfway, the file is not
        # marked as loaded, and the next run picks it up again.
        con.execute("BEGIN")
        file_id = con.execute(
            "INSERT INTO raw.files (file_name, portal, file_date, fingerprint, row_count, status, reason, run_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING file_id",
            [path.name, portal, day, mark, len(rows), status, reason, res.run_id]).fetchone()[0]
        if rows and portal in portals:
            con.executemany("INSERT INTO raw.order_lines VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            [(file_id, portal, *r) for r in rows])
            res.raw_rows_new += len(rows)
        elif rows:
            marks = ", ".join("?" * (len(rows[0]) + 1))
            con.executemany(f"INSERT INTO {plan_files[portal]['table']} VALUES ({marks})",
                            [(file_id, *r) for r in rows])
        res.new += bool(rows)
        con.execute("COMMIT")


def link_skus(con, matcher):
    codes = con.execute("SELECT DISTINCT portal, portal_code FROM raw.order_lines").fetchall()
    con.execute("CREATE OR REPLACE TABLE ref.sku_links "
                "(portal TEXT, portal_code TEXT, master_sku TEXT, method TEXT, suggestion TEXT)")
    if codes:
        con.executemany("INSERT INTO ref.sku_links VALUES (?, ?, ?, ?, ?)",
                        [(p, c, *matcher.match(p, c)) for p, c in codes])


def run_checks(con, res):
    """Each file in sql/checks returns one row per problem. No rows means it passed.

    The first line of the file says what a problem does:
        block        nothing is published
        block plan   sales are published, the production plan isn't
        warn         everything is published, the problem is only reported
    """
    for path in sorted((ROOT / "sql" / "checks").glob("*.sql")):
        text = path.read_text()
        severity = text.splitlines()[0].split(":")[1].strip()
        problems = [r[0] for r in con.execute(text).fetchall()]
        name = path.stem[3:].replace("_", " ")
        res.checks.append((name, severity, problems))
        con.execute("INSERT INTO meta.check_results VALUES (?, ?, ?, ?, ?)",
                    [res.run_id, name, severity, len(problems), "; ".join(problems[:5]) or None])
    failed = {severity for _, severity, problems in res.checks if problems}
    res.published = "block" not in failed
    # The plan is built on sales, so it can't be right when sales aren't.
    res.plan_published = res.published and "block plan" not in failed


def publish(con, tables, output):
    con.execute("BEGIN")
    for t in tables:
        con.execute(f"CREATE OR REPLACE TABLE mart.{t} AS SELECT * FROM build.{t}")
    con.execute("COMMIT")
    if output:
        Path(output).mkdir(parents=True, exist_ok=True)
        for t in tables:
            cur = con.execute(f"SELECT * FROM mart.{t}")
            with open(Path(output) / f"{t}.csv", "w", newline="") as f:
                w = csv.writer(f, lineterminator="\n")
                w.writerow([d[0] for d in cur.description])
                w.writerows(cur.fetchall())


def run(landing="landing", db="warehouse.duckdb", output="output", as_of=None, reference=ROOT / "reference"):
    start = time.perf_counter()
    portals, plan = load_portals(), load_plan_settings()
    con = duckdb.connect(str(db))
    try:
        sql(con, "01_tables.sql")
        res = Result(run_id=con.execute("SELECT nextval('meta.run_seq')").fetchone()[0])

        load_files(con, landing, portals, plan["files"], res)
        res.as_of = as_of or con.execute("SELECT max(file_date) FROM raw.files").fetchone()[0]
        if res.as_of is None:
            raise SystemExit(f"No portal files found in {landing}/")
        con.execute("SET VARIABLE as_of = CAST(? AS DATE)", [res.as_of])
        con.execute("SET VARIABLE run_id = ?", [res.run_id])

        load_lookups(con, portals, plan, reference)
        link_skus(con, Matcher(portals, reference))
        sql(con, "02_core.sql")
        sql(con, "03_build_marts.sql")
        sql(con, "04_production.sql")

        run_checks(con, res)
        publish(con, SALES_TABLES * res.published + PLAN_TABLES * res.plan_published, output)

        res.raw_rows = con.execute("SELECT count(*) FROM raw.order_lines").fetchone()[0]
        res.order_lines = con.execute("SELECT count(*) FROM core.order_lines").fetchone()[0]
        res.methods = con.execute(
            "SELECT method, count(DISTINCT (portal, portal_code)), count(*) FROM core.order_lines "
            "JOIN ref.sku_links USING (portal, portal_code) GROUP BY method ORDER BY 3 DESC").fetchall()
        res.summary = con.execute("SELECT * FROM build.portal_summary").fetchall()
        res.stock = con.execute(
            "SELECT stock_status, count(*), sum(in_stock) FROM build.production_plan GROUP BY stock_status "
            "ORDER BY list_position(['Out of stock', 'Under 7 days', 'Low', 'Healthy', 'Excess', 'No sales'], "
            "stock_status)").fetchall()
        res.plan = con.execute("SELECT priority, sku, stock_status, sold_per_day, in_stock, in_production, produce "
                               "FROM build.production_plan WHERE produce > 0 ORDER BY priority").fetchall()
        res.review = con.execute("SELECT po_no, sku, pending, suggestion FROM build.open_orders_to_check").fetchall()
        res.plan_totals = (len(res.plan), sum(r[-1] for r in res.plan))
        con.execute("INSERT INTO meta.runs (run_id, as_of, files_new, files_skipped, files_rejected, raw_rows_new, "
                    "published, plan_published) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [res.run_id, res.as_of, res.new, res.skipped, len(res.rejected), res.raw_rows_new,
                     res.published, res.plan_published])
        res.seconds = time.perf_counter() - start
        return res
    finally:
        con.close()


# ------------------------------------------------------------------ reporting
def headline(r):
    if r.plan_published:
        return "PUBLISHED", "sales tables and the production plan are updated."
    if r.published:
        return "PARTLY PUBLISHED", "sales tables are updated. The production plan still shows the last good run."
    return "NOT PUBLISHED", "a check failed. All tables still show the last good run."


def as_text(r):
    out = [f"RUN {r.run_id} | report date {r.as_of} | {r.seconds:.1f} sec", "",
           f"FILES     {r.new} new, {r.skipped} already loaded, {len(r.rejected)} rejected",
           f"ORDERS    {r.raw_rows:,} raw rows -> {r.order_lines:,} order lines "
           f"({r.raw_rows - r.order_lines:,} were repeats)", "",
           "SKU MATCHING"]
    out += [f"  {m:<10} {codes:>4} codes  {lines:>6,} lines  {100 * lines / r.order_lines:5.1f}%"
            for m, codes, lines in r.methods]
    out += ["", "CHECKS"]
    for name, sev, problems in r.checks:
        mark = "ok" if not problems else {"block": "BLOCK", "block plan": "BLOCK PLAN", "warn": "warn"}[sev]
        out.append(f"  {mark:<5} {name}")
        out += [f"          {p}" for p in problems[:5]]
        if len(problems) > 5:
            out.append(f"          ... and {len(problems) - 5} more")
    out += ["", "NET SALES BY PORTAL" + ("" if r.published else "  (not published)")]
    out += [f"  {p:<9} {n:>6,} lines  {int(pcs):>6,} pcs  Rs {int(net):>10,}  {share:>5}%"
            for p, n, pcs, net, share, *_ in r.summary]
    note = "" if r.plan_published else "  (not published)"
    out += ["", "STOCK STATUS" + note]
    out += [f"  {status:<13} {skus:>3} {'SKU ' if skus == 1 else 'SKUs'}  {int(pcs):>6,} pcs" for status, skus, pcs in r.stock]
    out += ["", f"PRODUCTION PLAN  {r.plan_totals[0]} SKUs, {r.plan_totals[1]:,} pieces to produce{note}"]
    out += [f"  #{n:<3} {sku:<16} {status:<13} sells {float(day):>5.2f} a day  stock {stock:>4}  "
            f"in production {int(wip):>4}  -> make {make}" for n, sku, status, day, stock, wip, make in r.plan[:5]]
    if r.review:
        out += ["", "OPEN ORDERS TO LOOK AT" + note]
        out += [f"  {po}  {sku:<16} {int(pcs):>4} pcs  {why}" for po, sku, pcs, why in r.review]
    out += ["", "{}: {}".format(*headline(r))]
    return "\n".join(out)


def as_markdown(r):
    icon = "✅" if r.plan_published else "⚠️" if r.published else "⛔"
    title, text = headline(r)
    out = [f"## {icon} {title.capitalize()}", "", text[0].upper() + text[1:], "",
           f"Report date **{r.as_of}** · {r.new} new files, {r.skipped} already loaded, "
           f"{len(r.rejected)} rejected · {r.raw_rows:,} raw rows → {r.order_lines:,} order lines", "",
           "### What to produce first" + ("" if r.plan_published else " (not published)"), "",
           f"{r.plan_totals[0]} SKUs, **{r.plan_totals[1]:,} pieces** in total.", "",
           "| # | SKU | Stock status | Sold a day | In stock | In production | Produce |",
           "|--:|---|---|--:|--:|--:|--:|"]
    out += [f"| {n} | {sku} | {status} | {day} | {stock} | {int(wip)} | **{make}** |"
            for n, sku, status, day, stock, wip, make in r.plan[:10]]
    out += ["", "### Checks", "", "| Check | Result | Details |", "|---|---|---|"]
    for name, sev, problems in r.checks:
        mark = "✅ ok" if not problems else "⚠️ warn" if sev == "warn" else f"⛔ {sev}"
        out.append(f"| {name} | {mark} | {'<br>'.join(p.replace('|', '/') for p in problems[:5])} |")
    out += ["", "### Sales", "", "| Portal | Lines | Pieces | Net sales (₹) | Share | Cancelled | Matched |",
            "|---|--:|--:|--:|--:|--:|--:|"]
    out += [f"| {p} | {n:,} | {int(pcs):,} | {int(net):,} | {sh}% | {c}% | {m}% |"
            for p, n, pcs, net, sh, c, m in r.summary]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--landing", default="landing", help="folder with the raw portal files")
    ap.add_argument("--db", default="warehouse.duckdb")
    ap.add_argument("--output", default="output", help="folder for the published CSVs")
    ap.add_argument("--as-of", type=date.fromisoformat, help="report date (default: newest file date)")
    ap.add_argument("--report", help="also write the run report as Markdown to this file")
    a = ap.parse_args()
    res = run(a.landing, a.db, a.output, a.as_of)
    print(as_text(res))
    if a.report:
        with open(a.report, "a", encoding="utf-8") as f:
            f.write(as_markdown(res))
    sys.exit(0 if res.plan_published else 1)


if __name__ == "__main__":
    main()
