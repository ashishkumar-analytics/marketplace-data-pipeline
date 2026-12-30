-- severity: warn
-- Codes to link by hand in reference/listing_links.csv.
SELECT portal || ' ' || trim(replace(portal_code, '"', '')) || ' (' || order_lines || if(order_lines = 1, ' line)', ' lines)')
       || coalesce(', closest is ' || suggestion, ', nothing close: new style?') AS problem
FROM build.unmatched_codes
ORDER BY order_lines DESC, 1
