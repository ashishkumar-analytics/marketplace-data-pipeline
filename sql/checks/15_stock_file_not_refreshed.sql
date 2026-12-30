-- severity: warn
-- The stock file is identical to the one before it, so the export was probably not refreshed.
SELECT 'Stock file for ' || strftime(file_date, '%d %b') || ' is the same as the one for '
       || strftime(previous_date, '%d %b') AS problem
FROM (
    SELECT file_date, fingerprint,
           lag(file_date)   OVER (ORDER BY file_date, file_id) AS previous_date,
           lag(fingerprint) OVER (ORDER BY file_date, file_id) AS previous
    FROM raw.files
    WHERE portal = 'Stock' AND status = 'loaded' AND file_date <= getvariable('as_of')
    QUALIFY row_number() OVER (ORDER BY file_date DESC, file_id DESC) = 1
)
WHERE fingerprint = previous AND file_date <> previous_date
