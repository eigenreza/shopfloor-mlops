-- Daily data-quality mart: received minutes, gaps and duplicates removed per day.
{{ config(materialized='table') }}

SELECT
  device,
  CAST(minute_utc AS DATE) AS day,
  COUNT(*) AS minutes_received,
  SUM(CASE WHEN gap_minutes > 0 THEN 1 ELSE 0 END) AS gaps,
  SUM(gap_minutes) AS missing_minutes,
  SUM(CASE WHEN samples < 3 THEN 1 ELSE 0 END) AS thin_minutes,
  MIN(minute_utc) AS first_minute,
  MAX(minute_utc) AS last_minute
FROM {{ source('silver', 'silver_telemetry') }}
GROUP BY device, CAST(minute_utc AS DATE)
