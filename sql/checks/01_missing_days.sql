-- severity: block
-- Every portal in the config should have sales on every day up to the report date.
WITH first_days AS (
    SELECT p.portal, min(o.order_date) AS first_day
    FROM ref.portals p LEFT JOIN core.order_lines o USING (portal)
    GROUP BY p.portal
),
calendar AS (
    SELECT portal, CAST(unnest(generate_series(first_day, getvariable('as_of'), INTERVAL 1 DAY)) AS DATE) AS day
    FROM first_days WHERE first_day IS NOT NULL
)
SELECT portal || ' has no usable data at all' AS problem
FROM first_days WHERE first_day IS NULL
UNION ALL
SELECT c.portal || ' has no sales on ' || strftime(c.day, '%d %b')
FROM calendar c
WHERE NOT EXISTS (SELECT 1 FROM core.order_lines o WHERE o.portal = c.portal AND o.order_date = c.day)
ORDER BY 1
