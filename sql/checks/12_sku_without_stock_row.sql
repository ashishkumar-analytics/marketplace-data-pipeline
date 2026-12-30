-- severity: block plan
-- No row is not the same as zero stock. Treating it as zero would order a full lot for nothing.
SELECT m.sku || ' is not in the stock file' AS problem
FROM ref.sku_master m
WHERE NOT EXISTS (SELECT 1 FROM core.stock s WHERE s.sku = m.sku)
  AND EXISTS (SELECT 1 FROM core.stock)
ORDER BY 1
