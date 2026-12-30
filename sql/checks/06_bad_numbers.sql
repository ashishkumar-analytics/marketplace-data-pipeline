-- severity: block
-- Quantity must be above zero and the amount can't be negative or empty.
SELECT portal || ' line ' || line_id || ': qty ' || coalesce(qty::TEXT, 'empty')
       || ', amount ' || coalesce(net_amount::TEXT, 'empty') AS problem
FROM core.order_lines
WHERE qty IS NULL OR qty <= 0 OR net_amount IS NULL OR net_amount < 0
ORDER BY 1
