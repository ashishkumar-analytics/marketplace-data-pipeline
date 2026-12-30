-- severity: warn
-- The report date has less than half the usual number of lines (average of the 7 days before).
WITH daily AS (
    SELECT portal, order_date, count(*) AS n FROM core.order_lines GROUP BY ALL
)
SELECT t.portal || ': ' || t.n || ' lines, usually about ' || round(avg(h.n)) AS problem
FROM daily t
JOIN daily h ON h.portal = t.portal
            AND h.order_date BETWEEN t.order_date - 7 AND t.order_date - 1
WHERE t.order_date = getvariable('as_of')
GROUP BY t.portal, t.n
HAVING t.n < 0.5 * avg(h.n)
ORDER BY 1
