-- severity: block
-- Distinct lines in the raw files must equal the lines in core, portal by portal.
SELECT portal || ': ' || r.n || ' lines in the files, ' || coalesce(c.n, 0) || ' in core' AS problem
FROM (SELECT portal, count(DISTINCT line_id) AS n FROM raw.order_lines
      WHERE order_ts IS NOT NULL GROUP BY portal) r
LEFT JOIN (SELECT portal, count(*) AS n FROM core.order_lines GROUP BY portal) c USING (portal)
WHERE r.n IS DISTINCT FROM c.n
ORDER BY 1
