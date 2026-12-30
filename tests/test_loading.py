from datetime import date, timedelta

from conftest import END
from generator.make_raw_files import make_files, orders_for


def test_running_twice_changes_nothing(lab):
    lab.files()
    first = lab.run()
    sales = lab.ask("SELECT * FROM mart.daily_sales ORDER BY ALL")
    second = lab.run()
    assert (second.new, second.skipped) == (0, first.new)
    assert lab.ask("SELECT * FROM mart.daily_sales ORDER BY ALL") == sales


def test_same_file_under_another_name_is_skipped(lab):
    lab.files()
    newest = lab.landing / f"amazon_{END}.txt"
    (lab.landing / f"amazon_{END} (1).txt").write_bytes(newest.read_bytes())
    r = lab.run()
    assert (r.new, r.skipped) == (28, 1)          # 4 days x 7 files


def test_overlapping_files_give_each_line_once(lab):
    lab.files(portals=["amazon"])
    r = lab.run()
    days = [END - timedelta(days=d) for d in range(6)]            # 4 files, each with 3 days
    assert r.order_lines == sum(len(orders_for("amazon", d)) for d in days)
    assert r.raw_rows > 1.9 * r.order_lines


def test_day_by_day_gives_the_same_result_as_all_at_once(lab, tmp_path):
    from conftest import Lab
    other = Lab(tmp_path / "other")
    lab.files(days=5)
    lab.run()
    for back in range(4, -1, -1):
        make_files(other.landing, END - timedelta(days=back), 1)
        other.run()
    q = "SELECT * FROM mart.daily_sales ORDER BY ALL"
    assert lab.ask(q) == other.ask(q)


def test_status_comes_from_the_newest_file(lab):
    lab.files(days=1, end=END, portals=["flipkart"])
    lab.run()
    q = f"SELECT count(*) FROM core.order_lines WHERE status = 'Pending' AND order_date = DATE '{END}'"
    assert lab.one(q) == len(orders_for("flipkart", END))
    lab.files(days=1, end=END + timedelta(days=1), portals=["flipkart"])
    lab.run()
    assert lab.one(q) == 0


def test_an_old_file_that_arrives_late_does_not_undo_a_status(lab):
    lab.files(days=1, end=END, portals=["amazon"])
    lab.run()
    q = "SELECT line_id, status FROM core.order_lines WHERE order_date = DATE '2026-12-28' ORDER BY 1"
    before = lab.ask(q)
    lab.files(days=1, end=date(2026, 12, 28), portals=["amazon"])      # in this file they are all Pending
    lab.run()
    assert lab.ask(q) == before
    assert {s for _, s in before} == {"Shipped", "Cancelled"}


def test_amazon_orders_after_midnight_stay_on_the_indian_date(lab):
    lab.files(portals=["amazon"])
    lab.run()
    late = [o for o in orders_for("amazon", END) if o["when"].hour < 5]
    assert late                                        # these have the previous date in UTC
    for o in late:
        got = lab.one(f"SELECT order_date FROM core.order_lines WHERE line_id = '{o['line_id']}'")
        assert got == END


def test_a_crash_while_loading_does_not_mark_the_file_as_loaded(lab, monkeypatch):
    import pytest
    import pipeline.run as pr
    lab.files(days=1, portals=["amazon"])
    real = pr.read_file
    monkeypatch.setattr(pr, "read_file", lambda p, c: [r[:3] for r in real(p, c)])     # rows of the wrong shape
    with pytest.raises(Exception):
        lab.run()
    monkeypatch.undo()
    assert lab.run().new == 1
