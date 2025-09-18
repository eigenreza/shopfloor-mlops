# Data pipeline

Medallion layers: bronze holds data as it arrived, silver holds it cleaned and checked, gold holds tables ready for models and reports.

## Contracts

- **Telemetry, version 1** (`contracts/telemetry/v1.schema.json`): one message per device and minute with the contract version, device id, sequence number, the minute in replay time (UTC) and in dataset time, the replay cycle, the number of raw samples, and the analog and digital aggregates under short keys. Unknown fields are rejected. A change to the message is a new version of the contract, never an edit in place.
- **Image metadata** follows the dataset's split file (`object, split, label, image, mask`) and is checked when the inspection data is prepared.

## Landing checks (before data enters the lakehouse)

1. Every message is validated against the contract (JSON Schema).
2. The valid messages of a batch run through the Great Expectations suite `telemetry_landing_v1`: plausible ranges per signal, minimum at most mean and last, mean and last at most maximum, digital shares between 0 and 1, sample counts between 1 and 120, and no minute twice.
3. A batch with any failure goes to `quarantine/telemetry/date=.../` with a report naming each failed check and message; a clean batch goes to `landing/telemetry/date=.../`. File names come from the device and the sequence range, so landing the same batch twice writes the same file.

## Bronze and silver (Lakeflow Declarative Pipeline)

`databricks/pipelines/telemetry.sql` is generated from the same Python generators the local runs use (`python -m sfm.lakehouse.pipeline_sql`); a test fails if the committed file differs.

- `bronze_telemetry` (streaming table): every landed message as it arrived, with the source file and ingestion time. The analog and digital blocks stay JSON text, so a new signal never breaks ingestion.
- `bronze_historian` (streaming table): the migrated history, see [migration](migration.md).
- `silver_telemetry` (materialized view): typed and flat, one row per device and minute; duplicates removed (the lowest sequence number wins); the gap before each row in minutes. Expectations: minute, device and sample count present (rows dropped otherwise); pressures, oil temperature, motor current and loaded share within plausible ranges (counted and reported).
- `silver_historian_minutes`: the historian samples aggregated to the same minute format, so history and live data share one shape.

Pipelines are triggered, not continuous: the hourly Lakeflow Jobs run starts them. The free workspace allows one active pipeline per type, so runs never overlap.

## Gold (dbt)

The dbt project in `dbt/` runs on the Databricks SQL warehouse (and on DuckDB locally and in CI):

- `gold_features`: the feature table shared by training and scoring. It is generated from the same SQL that builds the training features (`python -m sfm.features.sql`); a test fails if the committed model differs. Primary key: device and minute.
- `gold_hourly_health`: coverage, delay from the minute to its arrival in the lakehouse, panel pressure, oil temperature, loaded share and load starts per hour.
- `gold_daily_quality`: received minutes, gaps and thin minutes per day.

dbt tests check keys, ranges and uniqueness; source freshness warns after 60 and fails after 90 minutes. `dbt docs generate` publishes the data catalogue.

## Training and scoring use the same code

- The offline aggregation of whole recordings (`sfm.ml.offline`) is checked against the gateway's per-minute aggregation on a real six-hour fixture.
- The feature SQL is checked against an independent pandas implementation for every window.
- The historian's minute SQL is checked against the offline aggregation.

## Replay

- Replay time = dataset time + offset; the offset maps 1 May 2020 00:00 to the go-live moment.
- When the recording ends (1 September 2020), the replay starts again from 1 May with the label "Replay cycle 2". From then on the models have seen the data; the site says so.
- Every event on the site shows both the replay time and the original dataset date.

## Idempotence and replays by date range

Every step can run again for a date range: the gateway resends from its outbox, landing file names are deterministic, silver removes duplicates, dbt rebuilds tables, and publishing checks the previous state against its manifest before writing.
