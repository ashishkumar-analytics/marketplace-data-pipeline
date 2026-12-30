-- severity: warn
-- Files from this run that couldn't be used.
SELECT file_name || ': ' || reason AS problem
FROM raw.files
WHERE status = 'rejected' AND run_id = getvariable('run_id')
ORDER BY 1
