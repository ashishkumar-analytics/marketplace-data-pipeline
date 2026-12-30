-- severity: block plan
-- Negative stock, more received than issued, or an order status nobody knows.
SELECT sku || ' has ' || available || ' pieces in stock' AS problem FROM core.stock WHERE available < 0
UNION ALL
SELECT po_no || ': ' || received || ' received, only ' || issued || ' issued'
FROM core.production_orders WHERE received > issued OR issued < 0 OR received < 0
UNION ALL
SELECT po_no || ' has the status "' || status || '"'
FROM core.production_orders WHERE status NOT IN ('Open', 'Closed', 'Cancelled')
ORDER BY 1
