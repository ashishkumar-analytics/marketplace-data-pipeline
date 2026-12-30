-- severity: block
-- After combos are split into pieces, each order line must still total what was paid.
SELECT o.portal || ' line ' || o.line_id || ': paid ' || o.net_amount || ', split into ' || p.total AS problem
FROM core.order_lines o
JOIN (SELECT portal, line_id, sum(net_amount) AS total FROM core.product_lines GROUP BY ALL) p
  USING (portal, line_id)
WHERE o.net_amount <> p.total
ORDER BY 1
