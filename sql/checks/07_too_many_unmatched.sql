-- severity: block
-- A few unmatched codes are normal. More than 3% on a portal means a listing file is out of date.
SELECT portal || ': ' || round(100.0 * avg((master_sku IS NULL)::INT), 1) || '% of lines have no master SKU' AS problem
FROM core.order_lines
GROUP BY portal
HAVING avg((master_sku IS NULL)::INT) > 0.03
ORDER BY 1
