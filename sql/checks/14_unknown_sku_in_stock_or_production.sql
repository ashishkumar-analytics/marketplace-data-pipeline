-- severity: warn
-- Codes in the stock or production file that aren't in the SKU master, so the plan leaves them out.
SELECT x.source || ' has ' || x.sku || ' (' || x.pieces || ' pcs)' AS problem
FROM (
    SELECT 'Stock' AS source, sku, available AS pieces FROM core.stock
    UNION ALL
    SELECT 'Production', sku, sum(pending) FROM core.production_orders GROUP BY sku HAVING sum(pending) > 0
) x
WHERE NOT EXISTS (SELECT 1 FROM ref.sku_master m WHERE m.sku = x.sku)
ORDER BY 1
