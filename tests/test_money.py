from datetime import timedelta

from conftest import END
from generator.make_raw_files import orders_for


def test_net_sales_match_the_orders_that_were_generated(lab):
    """Recount from the generator, without using any pipeline code."""
    lab.files()
    lab.run()
    days = [END - timedelta(days=d) for d in range(6)]
    for portal in ["amazon", "flipkart", "myntra", "ajio"]:
        want = 0
        for day in days:
            for o in orders_for(portal, day):
                if o["cancelled"] and day != END:              # the newest day is still Pending
                    continue
                want += o["unit"] * o["qty"] - (o["discount"] if portal == "amazon" else 0)
        assert float(lab.one(f"SELECT net_sales FROM mart.portal_summary WHERE portal = '{portal.title()}'")) == want


def test_a_combo_becomes_its_pieces(lab):
    lab.files(days=10)
    lab.run()
    rows = lab.ask("""
        SELECT o.qty, o.net_amount, list(p.master_sku ORDER BY p.master_sku), list(p.pieces ORDER BY p.master_sku),
               sum(p.net_amount)
        FROM core.order_lines o JOIN core.product_lines p USING (portal, line_id)
        WHERE o.master_sku = 'DW-CB3-SHT-BLKBLU-M' GROUP BY o.portal, o.line_id, o.qty, o.net_amount""")
    assert rows
    for qty, paid, skus, pieces, total in rows:
        assert skus == ["DW-SHT-BLK-M", "DW-SHT-BLU-M"]
        assert pieces == [2 * qty, 1 * qty]
        assert total == paid


def test_unmatched_sales_still_count_in_the_portal_total(lab):
    lab.files(days=10)
    lab.run()
    assert lab.one("SELECT sum(net_sales) FROM mart.daily_sales WHERE master_sku = 'UNMATCHED'") > 0
    assert lab.one("SELECT sum(net_sales) FROM mart.daily_sales") == lab.one(
        "SELECT sum(net_amount) FROM core.order_lines WHERE status <> 'Cancelled'")
