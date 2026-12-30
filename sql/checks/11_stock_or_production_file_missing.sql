-- severity: block plan
-- The plan needs stock and production as they were on the report date.
SELECT n.name || ' file for ' || strftime(getvariable('as_of'), '%d %b') || ' is missing'
       || coalesce(' (newest is ' || strftime(max(f.file_date), '%d %b') || ')', '') AS problem
FROM (VALUES ('Stock'), ('Production')) n(name)
LEFT JOIN raw.files f ON f.portal = n.name AND f.status = 'loaded' AND f.file_date <= getvariable('as_of')
GROUP BY n.name
HAVING max(f.file_date) IS DISTINCT FROM getvariable('as_of')
ORDER BY 1
