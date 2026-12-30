-- What to produce, from three things: how fast each SKU sells, what is in
-- stock, and what is already in production.

-- Stock and production files are full snapshots, so only the newest one counts.
CREATE OR REPLACE TABLE core.stock AS
SELECT upper(trim(sku)) AS sku, sum(available) AS available, sum(damaged) AS damaged
FROM raw.stock
WHERE file_id = (SELECT arg_max(file_id, (file_date, file_id)) FROM raw.files
                 WHERE portal = 'Stock' AND status = 'loaded' AND file_date <= getvariable('as_of'))
GROUP BY ALL;

CREATE OR REPLACE TABLE core.production_orders AS
SELECT po_no, upper(trim(sku)) AS sku, issued, received, status,
       CASE WHEN status = 'Open' THEN greatest(issued - received, 0) ELSE 0 END AS pending
FROM raw.production_orders
WHERE file_id = (SELECT arg_max(file_id, (file_date, file_id)) FROM raw.files
                 WHERE portal = 'Production' AND status = 'loaded' AND file_date <= getvariable('as_of'));

CREATE OR REPLACE TABLE build.production_plan AS
WITH period AS (
    -- 30 days, or fewer while the history is still short
    SELECT getvariable('as_of') - s.velocity_days + 1 AS from_day,
           least(s.velocity_days, date_diff('day', min(p.order_date), getvariable('as_of')) + 1) AS days
    FROM core.product_lines p CROSS JOIN ref.plan_settings s
    GROUP BY s.velocity_days
),
sold AS (
    SELECT p.master_sku AS sku,
           sum(p.pieces)                                   AS pieces,
           coalesce(sum(p.pieces) FILTER (p.from_combo), 0) AS from_combos
    FROM core.product_lines p CROSS JOIN period
    WHERE p.status <> 'Cancelled'
      AND p.order_date BETWEEN period.from_day AND getvariable('as_of')
    GROUP BY 1
),
pending AS (
    SELECT sku, sum(pending) AS pieces FROM core.production_orders GROUP BY sku
),
base AS (
    SELECT
        m.sku, m.style_name, m.colour, m.size, m.season,
        coalesce(sold.pieces, 0)        AS sold_pieces,
        coalesce(sold.from_combos, 0)   AS sold_in_combos,
        coalesce(sold.pieces, 0) * 1.0 / period.days AS per_day,
        coalesce(stock.available, 0)    AS in_stock,
        coalesce(pending.pieces, 0)     AS in_production
    FROM ref.sku_master m
    CROSS JOIN period
    LEFT JOIN sold              ON sold.sku = m.sku
    LEFT JOIN core.stock stock  ON stock.sku = m.sku
    LEFT JOIN pending           ON pending.sku = m.sku
),
cover AS (
    SELECT b.*, s.cover_days, s.low_days, s.critical_days, f.factor,
           in_stock / nullif(per_day, 0)                    AS days_left,
           (in_stock + in_production) / nullif(per_day, 0)  AS days_with_production,
           -- the inner round stops 108.00000000000001 from becoming 109
           CAST(ceil(round(per_day * f.factor * s.cover_days, 6)) AS INTEGER) AS target_stock
    FROM base b
    CROSS JOIN ref.plan_settings s
    JOIN ref.season_factor f ON f.season = b.season
),
plan AS (
    SELECT c.*,
           greatest(target_stock - in_stock - in_production, 0) AS produce,
           CASE WHEN in_stock <= 0              THEN 'Out of stock'
                WHEN per_day = 0                THEN 'No sales'
                WHEN days_left < critical_days  THEN 'Under 7 days'
                WHEN days_left < low_days       THEN 'Low'
                WHEN days_left <= cover_days    THEN 'Healthy'
                ELSE 'Excess' END            AS stock_status
    FROM cover c
)
SELECT
    -- most urgent first: least cover with production counted, then the faster seller
    CASE WHEN produce > 0 THEN row_number() OVER (
        ORDER BY produce > 0 DESC, days_with_production, per_day DESC, sku) END AS priority,
    sku, style_name, colour, size, season, stock_status,
    sold_pieces, sold_in_combos,
    round(per_day, 2)              AS sold_per_day,
    in_stock,
    round(days_left, 1)            AS days_left,
    in_production,
    round(days_with_production, 1) AS days_with_production,
    target_stock,
    produce
FROM plan
ORDER BY priority NULLS LAST, days_left;

-- Open orders that need a decision: receive first, or reduce.
CREATE OR REPLACE TABLE build.open_orders_to_check AS
SELECT o.po_no, o.sku, o.pending, p.in_stock, p.days_left, p.stock_status,
       CASE p.stock_status
            WHEN 'No sales'     THEN 'no sales: hold or cancel'
            WHEN 'Excess'       THEN floor(p.days_left)::INT || ' days of stock already: reduce or delay'
            WHEN 'Out of stock' THEN 'nothing left in stock: receive this first'
            ELSE 'stock for only ' || p.days_left || ' days: receive this first' END AS suggestion
FROM core.production_orders o
JOIN build.production_plan p USING (sku)
WHERE o.pending > 0 AND p.stock_status IN ('Out of stock', 'Under 7 days', 'Excess', 'No sales')
ORDER BY p.days_left NULLS LAST, o.po_no;
