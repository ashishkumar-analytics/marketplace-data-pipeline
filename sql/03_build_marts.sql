-- Built in the "build" schema first. The checks run on these, and only then are
-- they copied to "mart", so a dashboard never reads half-finished numbers.

CREATE OR REPLACE TABLE build.daily_sales AS
SELECT
    p.order_date, p.portal, p.master_sku, m.style_name, m.colour, m.size, m.category,
    sum(p.pieces)              AS pieces,
    sum(p.net_amount)          AS net_sales,
    count(DISTINCT p.line_id)  AS order_lines
FROM core.product_lines p
LEFT JOIN ref.sku_master m ON m.sku = p.master_sku
WHERE p.status <> 'Cancelled'
GROUP BY ALL
ORDER BY p.order_date, p.portal, p.master_sku;

CREATE OR REPLACE TABLE build.portal_summary AS
WITH lines AS (
    SELECT
        portal,
        count(*)                                                        AS order_lines,
        round(100.0 * avg((status = 'Cancelled')::INT), 1)              AS cancelled_pct,
        round(100.0 * avg((master_sku IS NOT NULL)::INT), 1)            AS matched_pct
    FROM core.order_lines GROUP BY portal
),
sales AS (
    SELECT portal, sum(pieces) AS pieces, sum(net_sales) AS net_sales
    FROM build.daily_sales GROUP BY portal
)
SELECT portal, order_lines, pieces, net_sales,
       round(100.0 * net_sales / sum(net_sales) OVER (), 1) AS share_pct,
       cancelled_pct, matched_pct
FROM lines JOIN sales USING (portal)
ORDER BY net_sales DESC;

CREATE OR REPLACE TABLE build.unmatched_codes AS
SELECT
    o.portal, o.portal_code, l.suggestion,
    count(*)          AS order_lines,
    sum(o.net_amount) AS net_amount,
    max(o.order_date) AS last_sold
FROM core.order_lines o
JOIN ref.sku_links l USING (portal, portal_code)
WHERE o.master_sku IS NULL
GROUP BY ALL
ORDER BY net_amount DESC;
