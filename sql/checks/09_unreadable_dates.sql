-- severity: warn
-- Single rows left out because their date can't be read and no other file has the line.
SELECT r.portal || ' line ' || coalesce(r.line_id, '?') || ': "' || r.order_ts_text || '"' AS problem
FROM raw.order_lines r
LEFT JOIN core.order_lines o ON o.portal = r.portal AND o.line_id = r.line_id
WHERE r.order_ts IS NULL AND o.line_id IS NULL
ORDER BY 1
