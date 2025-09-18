# Architecture

![Architecture](architecture.svg)

## What runs where

| Part | Where | When |
|---|---|---|
| Controller (OPC UA server) and edge gateway | GitHub Actions runner (prod); Docker Compose (dev) | every 15 minutes, at minutes 7, 22, 37 and 52 |
| IoT hub | Azure IoT Hub, Free tier | always on |
| Consumer (contract and Great Expectations, landing) | GitHub Actions runner, right after the gateway | every 15 minutes |
| Pipelines (bronze, silver), features, scoring, shadow scoring, monitoring | Databricks Free Edition, Lakeflow Jobs, serverless | hourly |
| Gold marts and tests, data catalogue | dbt on the Databricks SQL warehouse | daily |
| Retraining check, drift, audit, housekeeping | Lakeflow Jobs and GitHub Actions | weekly |
| On-demand scoring | Databricks model-serving endpoint (CPU, scales to zero), ONNX copy in the API as fallback | on request |
| API: assistant, audit of the sample plant, image uploads | Azure App Service F1 | on request; sleeps when idle |
| Site | GitHub Pages (static) | refreshed daily |

The plant side runs in short scheduled bursts, not as a permanently running device. Each burst sends everything that became due since the last successful send, read from a checkpoint, so a late or skipped run is caught up by the next one. Scheduled GitHub Actions runs can start late; the actual delay is measured and shown on the Platform tab.

## The data path

1. **Controller.** An OPC UA server (asyncua) exposes the 15 MetroPT-3 signals as variables of a `CompressedAirUnit` object. It replays the recording on today's clock: replay time = dataset time + a fixed offset that maps 1 May 2020 to the go-live moment. It also answers OPC UA history reads for any past interval, as a controller with a local historian does.
2. **Edge gateway.** Reads the controller's history from its checkpoint (the end of the last closed minute), aggregates each minute (mean, minimum, maximum and last value per analog signal; share of time active and number of switches per digital signal) and keeps the message in a SQLite outbox until the hub acknowledges it. A daily budget of metered message blocks keeps the total under the Free tier's 8,000 messages per day. The device twin reports the gateway's version, buffer depth and last send.
3. **IoT hub.** Device-to-cloud messages over MQTT. The built-in Event Hubs-compatible endpoint keeps them for one day (the Free tier's maximum).
4. **Consumer.** Reads the endpoint with a consumer group, keeps per-partition checkpoints in the volume, validates each message against the telemetry contract (`contracts/telemetry/v1.schema.json`) and each batch against the Great Expectations suite, and writes newline-delimited JSON to `landing/` or, with a report, to `quarantine/`.
5. **Lakehouse.** See [data pipeline](data-pipeline.md).
6. **Models and scores.** See [MLOps](mlops.md) and [inspection](inspection.md).
7. **Publish.** A daily run turns gold tables, scores, reports and the dbt docs into static files with a checksum manifest and deploys the site.

dev and test never use the IoT hub (one free hub per subscription is kept for prod); they use a local Mosquitto broker with the same topic layout and message bytes.

## Repository layout

| Folder | Contents |
|---|---|
| `src/sfm/plant`, `src/sfm/edge` | controller and gateway |
| `src/sfm/cloud` | consumer, landing checks, volume sink, Event Hubs source |
| `src/sfm/lakehouse`, `databricks/`, `dbt/` | pipeline SQL, Asset Bundle, dbt project |
| `src/sfm/migration` | historian seed, extraction and reconciliation |
| `src/sfm/features`, `src/sfm/ml`, `src/sfm/inspection` | features, models, evaluation, registry |
| `src/sfm/monitoring` | drift, service levels, promotion |
| `src/sfm/agents`, `src/sfm/audit`, `prompts/` | assistant, MCP server, audit agent |
| `src/sfm/api` | HTTP API |
| `src/sfm/ops` | scheduled cycle, publishing, deployment records |
| `web/` | the site |
| `infra/` | Terraform modules, environments, cost-guard policy |
| `deploy/` | Dockerfiles, Helm chart, Mosquitto configuration |
| `blueprint/` | template for a new plant project |
| `examples/sample-plant/` | deliberately flawed repository for the audit agent's evaluation |
| `results/` | evaluation results that the README and the site read |
