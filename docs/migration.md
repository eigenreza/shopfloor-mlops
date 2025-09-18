# Historian migration

Before go-live, the compressor's history lives in an on-premises historian. Here that historian is TimescaleDB in Docker, seeded with the MetroPT-3 samples from before 1 May 2020 on the plant's clock, with values stored at three decimals as a historian would.

## How it moves

- **Incremental extraction with a watermark.** Each run reads rows strictly after the stored watermark, in time order and in chunks, up to an optional upper bound, and writes each chunk as a Parquet file to `landing/historian/date=.../` before moving the watermark. A run that stops part way resumes from the last written chunk. Rows that share the last timestamp of a full chunk are never split across chunks.
- **Reconciliation per day.** Source and target are compared day by day: row count, first and last timestamp, and an order-independent checksum (the sum, modulo 2 to the power 32, of a 32-bit hash of each row's canonical text). The source side is computed inside the database in SQL; the target side in Python on the landed files; both use the same canonical text.
- **Report.** `results/migration/migration_report.json` lists every day with both counts and checksums and whether they match.

## Late-arriving rows

A row that arrives in the source after the watermark has passed its timestamp is not picked up by the next run. The per-day reconciliation catches it, because that day's count and checksum no longer match; the fix is to re-extract that day.

## Tests

- Unit tests: canonical text, chunked and resumable extraction, late rows after the watermark, matching and mismatching days (`tests/unit/test_migration.py`).
- Integration test against a real TimescaleDB: extraction, reconciliation, and detection of a single changed value (`tests/integration/test_historian.py`).

## Run it

```bash
docker compose up -d historian
python -m sfm.migration.historian seed --go-live 2026-12-01T00:00:00Z
python -m sfm.migration.historian migrate --target data/work/volume
```

At go-live, the migration runs once into the prod volume and the pipeline picks it up as `bronze_historian`.
