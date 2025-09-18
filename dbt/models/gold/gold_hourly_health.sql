-- Hourly machine summary for reports and the site: data coverage, delay from the minute to
-- its arrival in the lakehouse, and the compressor's duty.
{{ config(materialized='table') }}

SELECT
  device,
  date_trunc('hour', minute_utc) AS hour_utc,
  COUNT(*) AS minutes_received,
  ROUND(COUNT(*) / 60.0, 4) AS coverage,
  MAX(cycle) AS replay_cycle,
  ROUND(AVG(tp3_mean), 3) AS panel_pressure_bar,
  ROUND(AVG(oil_mean), 2) AS oil_temperature_c,
  ROUND(AVG(dve_on_share), 4) AS loaded_share,
  SUM(dve_changes) / 2.0 AS load_starts,
  MAX({{ minutes_between('minute_utc', 'ingested_at') }}) AS max_delay_minutes,
  AVG({{ minutes_between('minute_utc', 'ingested_at') }}) AS mean_delay_minutes
FROM {{ source('silver', 'silver_telemetry') }}
GROUP BY device, date_trunc('hour', minute_utc)
