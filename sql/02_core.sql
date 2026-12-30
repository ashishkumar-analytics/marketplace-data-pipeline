-- One row per order line, from the newest file that has it.
-- "Newest" goes by the date of the file, not by when it was loaded, so an old
-- file that arrives late can't turn a Cancelled order back into Pending.
CREATE OR REPLACE TABLE core.order_lines AS
WITH ranked AS (
    SELECT
        r.*,
        f.file_date,
        row_number() OVER (
            PARTITION BY r.portal, r.line_id
            ORDER BY f.file_date DESC, r.file_id DESC, r.row_no DESC
        ) AS version_rank
    FROM raw.order_lines r
    JOIN raw.files f USING (file_id)
    WHERE r.order_ts IS NOT NULL
)
SELECT
    k.portal,
    k.line_id,
    k.order_id,
    k.order_ts,
    CAST(k.order_ts AS DATE)                      AS order_date,
    k.portal_code,
    l.master_sku,
    l.method                                      AS match_method,
    CAST(k.qty AS INTEGER)                        AS qty,
    CAST(k.amount - k.discount AS DECIMAL(12, 2)) AS net_amount,
    s.status,
    k.status_text,
    k.ship_state,
    k.file_id
FROM ranked k
LEFT JOIN ref.sku_links l USING (portal, portal_code)
LEFT JOIN ref.statuses  s USING (portal, status_text)
WHERE k.version_rank = 1;

-- One row per product piece-line. A combo of 2 T-shirts becomes 2 rows, and its
-- amount is shared by MRP. The last part takes the leftover paise, so the parts
-- always add up to the amount that was paid.
CREATE OR REPLACE TABLE core.product_lines AS
WITH parts AS (
    SELECT sku AS sold_sku, sku AS master_sku, 1 AS pieces, mrp FROM ref.sku_master
    UNION ALL
    SELECT c.combo_sku, c.component_sku, c.pieces, m.mrp
    FROM ref.combo_map c
    JOIN ref.sku_master m ON m.sku = c.component_sku
),
shares AS (
    SELECT
        sold_sku, master_sku, pieces,
        pieces * mrp * 1.0 / sum(pieces * mrp) OVER (PARTITION BY sold_sku) AS share,
        row_number() OVER (PARTITION BY sold_sku ORDER BY master_sku)       AS part_no,
        count(*)     OVER (PARTITION BY sold_sku)                           AS part_count
    FROM parts
),
split AS (
    SELECT
        o.portal, o.line_id, o.order_id, o.order_date, o.status, o.ship_state, o.net_amount,
        coalesce(s.master_sku, 'UNMATCHED')              AS master_sku,
        o.qty * coalesce(s.pieces, 1)                    AS pieces,
        coalesce(s.part_count, 1) > 1                    AS from_combo,
        coalesce(s.part_no, 1)                           AS part_no,
        coalesce(s.part_count, 1)                        AS part_count,
        CAST(round(o.net_amount * coalesce(s.share, 1), 2) AS DECIMAL(12, 2)) AS part_amount
    FROM core.order_lines o
    LEFT JOIN shares s ON s.sold_sku = o.master_sku
)
SELECT
    portal, line_id, part_no, order_id, order_date, status, ship_state, master_sku, pieces, from_combo,
    CASE WHEN part_no < part_count THEN part_amount
         ELSE net_amount - coalesce(sum(part_amount) FILTER (part_no < part_count)
                                    OVER (PARTITION BY portal, line_id), 0)
    END AS net_amount
FROM split;
