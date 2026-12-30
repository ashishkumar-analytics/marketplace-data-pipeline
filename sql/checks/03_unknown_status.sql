-- severity: block
-- A status that isn't in config/portals.yml. Guessing could count a cancelled order as a sale.
SELECT portal || ' sent the status "' || status_text || '" on ' || count(*) || ' lines' AS problem
FROM core.order_lines
WHERE status IS NULL
GROUP BY portal, status_text
ORDER BY 1
