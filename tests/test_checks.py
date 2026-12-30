"""Damage the files on purpose and see that the pipeline stops, or doesn't, for the right reason."""
from datetime import timedelta

from conftest import END, problems
from generator.make_raw_files import break_files


def good_run_then_new_day(lab, how=None):
    """A good run, then the next day's files, damaged if asked."""
    lab.files()
    assert lab.run().published
    before = lab.ask("SELECT * FROM mart.daily_sales ORDER BY ALL")
    lab.files(days=1, end=END + timedelta(days=1))
    if how:
        break_files(lab.landing, END + timedelta(days=1), how)
    return before, lab.run()


def test_a_normal_new_day_is_published(lab):
    before, r = good_run_then_new_day(lab)
    assert r.plan_published and r.new == 7
    assert lab.ask("SELECT * FROM mart.daily_sales ORDER BY ALL") != before


def test_a_missing_file_blocks_and_keeps_the_last_good_numbers(lab):
    before, r = good_run_then_new_day(lab, "missing_file")
    assert not r.published
    assert problems(r, "missing days") == ["Flipkart has no sales on 30 Dec"]
    assert lab.ask("SELECT * FROM mart.daily_sales ORDER BY ALL") == before


def test_it_publishes_again_once_the_missing_file_arrives(lab):
    good_run_then_new_day(lab, "missing_file")
    lab.files(days=1, end=END + timedelta(days=1), portals=["flipkart"])
    assert lab.run().published


def test_dates_cut_by_excel_reject_the_file(lab):
    _, r = good_run_then_new_day(lab, "broken_dates")
    assert not r.published
    name, reason = r.rejected[0]
    assert name == "myntra_2026-12-30.csv" and "don't open it in Excel" in reason
    assert problems(r, "missing days") == ["Myntra has no sales on 30 Dec"]


def test_a_new_status_blocks(lab):
    _, r = good_run_then_new_day(lab, "new_status")
    assert not r.published
    assert "On Hold" in problems(r, "unknown status")[0]


def test_the_same_file_twice_is_harmless(lab):
    _, r = good_run_then_new_day(lab, "same_file_twice")
    assert r.published


def test_a_file_with_a_renamed_column_is_rejected(lab):
    lab.files()
    path = lab.landing / f"myntra_{END}.csv"
    path.write_text(path.read_text().replace("seller sku code", "sku", 1))
    r = lab.run()
    assert "columns missing: seller sku code" in r.rejected[0][1]


def test_a_rejected_file_loads_after_the_config_is_fixed(lab, monkeypatch):
    import pipeline.run as pr
    lab.files()
    portals = pr.load_portals()
    portals["Myntra"]["columns"]["amount"] = "amount"               # wrong column name in the config
    monkeypatch.setattr(pr, "load_portals", lambda: portals)
    r = lab.run()
    assert len(r.rejected) == 4 and not r.published
    assert problems(r, "missing days") == ["Myntra has no usable data at all"]
    monkeypatch.undo()
    r = lab.run()
    assert (r.new, r.skipped) == (4, 24) and r.plan_published


def test_too_many_unmatched_codes_blocks(lab):
    lab.files()
    path = lab.landing / f"amazon_{END}.txt"
    path.write_text(path.read_text().replace("DW", "ZZ"))
    r = lab.run()
    assert not r.published
    assert problems(r, "too many unmatched")[0].startswith("Amazon: ")


def test_a_zero_quantity_blocks(lab):
    lab.files(portals=["blinkit"])
    path = lab.landing / f"blinkit_{END}.csv"
    lines = path.read_text().splitlines()
    cells = lines[-1].split(",")
    lines[-1] = ",".join([cells[0], cells[1], "0", cells[3]])
    path.write_text("\n".join(lines) + "\n")
    r = lab.run()
    assert len(problems(r, "bad numbers")) == 1 and not r.published


def test_a_sudden_drop_warns_but_still_publishes(lab):
    lab.files(days=8)
    path = lab.landing / f"amazon_{END}.txt"
    lines = path.read_text().splitlines()
    path.write_text("\n".join(lines[:-35]) + "\n")
    r = lab.run()
    assert problems(r, "sudden drop") and r.published
