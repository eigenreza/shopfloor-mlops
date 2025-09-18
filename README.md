# shopfloor-mlops

An open platform that turns a plant's machine sensor data and product images into machine-learning results it can trust in production. It is shown end to end on public data: a compressor's sensor stream replayed live through a simulated controller and edge gateway into a lakehouse, and a visual inspection image set, with the testing, monitoring, rollout and governance that keep the models safe.

**Live demo: https://eigenreza.github.io/shopfloor-mlops/**

## In plain words

This is a working example of artificial intelligence in a factory, running live on real industrial data. It warns before a machine breaks down, finds faulty products from camera images, plans electricity use for the cheapest hours, and answers the maintenance team's questions in plain words from the plant's own data. Behind it runs the full engineering a real plant needs to trust those results: data collection from the machine, a cloud data platform, automatic quality checks, tested and versioned models, safe releases and monitoring.

## Try the live demo

Open **[eigenreza.github.io/shopfloor-mlops](https://eigenreza.github.io/shopfloor-mlops/)**. Every page starts with a short guide on how to read it.

| Page | What you can do |
|---|---|
| Overview | See whether the machine and the product line are fine right now, with the last 7 days of the machine's health score |
| Machine health | Compare three warning methods on real breakdowns: how many they caught, how many hours ahead, and how many false alarms they raised |
| Inspection | Click a product photo to see where the model finds a defect, change how strict the check is, or upload your own photo |
| Energy | See how moving energy-heavy batches to cheaper hours lowers the electricity bill |
| Assistant | Ask about the machine in plain words ("Is the machine OK?", "Which signals drove the last alarm?") and let it draft a work order for you to approve |
| Platform | Look behind the scenes: data freshness, quality checks, models in use, releases, and an AI infrastructure audit you can run live |

## The question

*How early can a machine's own sensor data warn of a breakdown without drowning the maintenance team in false alarms, and what does it take to run that, and visual quality inspection, safely in production?*

<!-- results:answer -->
On the untouched 2020 test, fixed threshold rules on the compressor's own signals warned of 3 of 3 reported air leaks, 36 and 48 hours ahead for 2 of them and only minutes ahead for the other, at 0.60 false alarms per week. An anomaly model warned of 1 of 3 at 1.81 false alarms per week, and an early-warning model trained on the single earlier failure warned of 1 of 3. On the second machine period (2022), the same frozen rules caught 1 of 2 failures and the anomaly model 1 of 2, both only after the failure had started; nothing warned of the oil leak, and no approach raised a false alarm in 11 weeks. Early warning is possible for some failures, simple rules are hard to beat with so few failures to learn from, and five failures are too few for firm rates.
<!-- /results:answer -->

## About the data

The compressor data comes from the air production unit of a metro train in Porto, used here as a stand-in for a factory's compressed-air unit, a common utility in plants. The product images come from a public inspection benchmark. The "plant" is the combination of the two, replayed on today's clock. Sources, licences and attribution are in [DATA_NOTICE.md](DATA_NOTICE.md).

## How it works

![Architecture: controller, gateway, IoT hub, consumer, lakehouse, models, API and site](docs/architecture.svg)

- **Plant side.** An OPC UA server plays the compressor's controller (OPC UA: the standard many factory machines and controllers use to share their readings). An edge gateway reads it, buffers when offline, aggregates each minute and sends one small message to Azure IoT Hub over MQTT, within the free daily message quota.
- **Ingestion.** A consumer reads the hub's Event Hubs-compatible endpoint, checks every batch against a versioned data contract and a Great Expectations suite, and lands it in a Unity Catalog volume, or in quarantine.
- **Lakehouse.** A lakehouse is a data platform that stores raw files and clean tables in one place. Medallion layers: bronze holds data as it arrived, silver holds it cleaned and checked, gold holds tables ready for models and reports. Lakeflow Declarative Pipelines with expectations build bronze and silver on Databricks; dbt builds and tests the gold marts and the feature table shared by training and scoring.
- **Migration.** The compressor's history before go-live moves from a simulated on-premises historian (TimescaleDB) with incremental watermark extraction and per-day reconciliation of row counts and checksums.
- **MLOps** (the routines that keep machine-learning models tested, deployed and watched in production). Three maintenance approaches are compared under frozen rules; models and prompts are versioned in MLflow with aliases; the champion scores every run, the challenger runs in shadow; drift, alarm rate and alarm precision are monitored; retraining follows a written promotion rule, and rollbacks are drilled.
- **Inspection.** A patch-based anomaly detector marks where a defect may be; a conformal threshold limits how many good parts are rejected.
- **Agents.** A maintenance assistant answers from the plant's data through read-only tools and drafts work orders for a person to approve; an audit agent writes an evidence-backed infrastructure and data audit and runs as a check on every change. Both use LangGraph with tools served by an MCP server, and are evaluated like models.
- **Energy.** A forecast of a plant's electricity use and a mixed-integer program (HiGHS) that moves flexible energy-heavy batches to cheaper hours under capacity and timing limits.
- **Delivery.** Terraform modules with dev/test/prod environments, GitHub Actions CI/CD with a protected prod approval, a cost-guard policy, scanning and an SBOM, service-level objectives with error budgets, and runbooks.

### What it covers

| Area | What is here |
|---|---|
| Data engineering | a data architecture from the plant floor to the cloud: OT (operational technology) controllers speaking OPC UA, an edge gateway, MQTT, data integration through an IoT hub, ELT into a medallion architecture (bronze, silver, gold) on a lakehouse, data modeling of time series sensor data in dbt, data contracts and data quality checks at every layer |
| Data migration | an on-premises to cloud migration of the historian: extract, transform and load (ETL) with an incremental watermark and per-day reconciliation |
| DataOps and DevOps | automated testing (tests written first for the core logic, in a test-driven development style), CI/CD with GitHub Actions, environment management across dev, test and prod, release approval before prod, rollback paths for code, models and prompts |
| Infrastructure | infrastructure as code with Terraform (reusable modules, one state per environment, plan checked before apply), secrets management without stored Azure secrets (OIDC, managed identity), role-based access control (RBAC) in Azure and Unity Catalog, cost control as policy as code |
| Data governance | Unity Catalog grants, tags and lineage, the dbt docs as data catalogue, an access matrix |
| Machine learning for manufacturing | predictive maintenance on industrial data with anomaly detection and a gradient-boosting classifier, explainability with SHAP, computer vision (machine vision) for quality inspection with conformal prediction, forecasting of electricity use, and production optimization by mixed-integer programming |
| MLOps | experiment tracking and a model registry in MLflow, batch scoring, model serving, champion and challenger with shadow deployment, model monitoring with drift detection, retraining with a promotion rule, model cards |
| LLMOps and AI agents | generative AI used where it helps: two AI agents built with LangGraph (agentic AI with tool calling through MCP), retrieval-augmented answers (RAG) from the runbooks and documentation, prompt versioning in a prompt registry, agent evaluation in CI, guardrails against prompt injection, a human in the loop for every work order, tracing of each agent run |
| Operations | containerization with Docker, Kubernetes with Helm, monitoring and alerting, service-level objectives with error budgets, runbooks, incident handling, security scanning (secret scanning, SBOM, image scanning) |
| Reuse | reusable templates: a blueprint for a new plant project, a discovery workshop template with the target architecture, an infrastructure and data audit, and a business value estimate |

Details: [architecture](docs/architecture.md), [data pipeline](docs/data-pipeline.md), [migration](docs/migration.md), [environments and CI/CD](docs/environments-and-cicd.md), [infrastructure](docs/infrastructure.md), [MLOps](docs/mlops.md), [inspection](docs/inspection.md), [agents and LLMOps](docs/agents-and-llmops.md), [security and governance](docs/security-and-governance.md), [monitoring and SLOs](docs/monitoring-and-slos.md), [runbook](docs/runbook.md), [incidents](docs/incidents.md), [enterprise mapping](docs/enterprise-mapping.md), [discovery template](docs/discovery-template.md), [value estimate](docs/value.md), [decisions](docs/decisions.md).

## Results

All numbers below are generated from the result files; a CI check fails if they disagree. Each untouched test set was scored once with thresholds frozen beforehand.

### Machine health: would each approach have warned in time?

<!-- results:maintenance -->
| Approach | Test 2020: failures warned | Median lead time | False alarms per week (95% interval) | Test 2022: failures warned | False alarms per week |
|---|---|---|---|---|---|
| Rules | 3 of 3 | 35.8 h before | 0.60 (0.23 to 1.18) | 1 of 2 | 0.00 (0 in 10.6 weeks) |
| Anomaly model | 1 of 3 | 33.9 h after start | 1.81 (1.25 to 2.41) | 1 of 2 | 0.00 (0 in 10.6 weeks) |
| Early warning | 1 of 3 | 3.9 h after start | 0.30 (0.08 to 0.64) | 0 of 2 | 0.00 (0 in 10.6 weeks) |
<!-- /results:maintenance -->

Failure by failure (lead time from the first alarm to the reported start of the failure):

<!-- results:failures -->
| Failure | Type | Rules | Anomaly model | Early warning |
|---|---|---|---|---|
| m3-f2 | air leak | 0.1 h before | not warned | not warned |
| m3-f3 | air leak | 47.7 h before | 33.9 h after start | 3.9 h after start |
| m3-f4 | air leak | 35.8 h before | not warned | not warned |
| m2-f1 | air leak | 1.3 h after start | 1.5 h after start | not warned |
| m2-f2 | oil leak | not warned | not warned | not warned |
<!-- /results:failures -->

Five failures are too few for percentages: one failure more or less changes a rate by a third or a half, so results are reported one by one.

### Visual inspection

<!-- results:inspection -->
| Product | Image AUROC | Pixel AUPRO (to 30% FPR) | Balanced: good parts rejected | Balanced: defects passed |
|---|---|---|---|---|
| Circuit board (pcb1) | 0.951 | 0.867 | 10 of 100 | 16 of 100 |
| Capsules | 0.696 | 0.663 | 2 of 60 | 65 of 100 |
| Cashew | 0.895 | 0.855 | 4 of 50 | 37 of 100 |
<!-- /results:inspection -->

### Agents

<!-- results:agents -->
| Evaluation set | Result |
|---|---|
| Assistant: Everyday questions | 18 of 20 |
| Assistant: Engineering questions | 19 of 20 |
| Assistant: Must refuse or redirect | 10 of 10 |
| Assistant: Work-order drafts (rule checks) | 10 of 10 |
| Audit agent: planted problems found | 26 of 26 |
| Audit agent: findings pointing to a planted problem | 13 of 13 |
| Audit agent: findings without evidence | 0 (dropped by the validator) |
<!-- /results:agents -->

## Data and licences

| Dataset | Use | Licence |
|---|---|---|
| MetroPT-3 (UCI Machine Learning Repository) | compressor sensor data, training and first test | CC BY 4.0 |
| MetroPT2 (Zenodo) | second machine period, second test | CC BY 4.0 |
| VisA (Amazon Science) | product images for inspection | CC BY 4.0 |
| Steel Industry Energy Consumption (UCI) | example load profile for the energy plan | CC BY 4.0 |
| Day-ahead prices, NO1 (ENTSO-E via hvakosterstrommen.no) | electricity prices for the energy plan | free use with attribution |

## Tools and formats

| Area | Tools |
|---|---|
| Plant and edge | asyncua (OPC UA), paho-mqtt, Azure IoT Device SDK, SQLite outbox |
| Ingestion | Azure IoT Hub (Free), Event Hubs SDK, JSON Schema contracts, Great Expectations |
| Lakehouse | Databricks Free Edition, Unity Catalog, Lakeflow Declarative Pipelines, Lakeflow Jobs, Delta Lake, dbt, DuckDB for local runs |
| Migration | TimescaleDB, Parquet |
| Machine learning | scikit-learn (isolation forest), LightGBM, PyTorch, ONNX, ONNX Runtime and ONNX Runtime Web, MLflow |
| Agents | LangGraph, MCP, Groq (openai/gpt-oss-120b) |
| Service | FastAPI (OpenAPI), Azure App Service F1 |
| Site | React, TypeScript, Vite, GitHub Pages |
| Infrastructure and delivery | Terraform, Databricks Asset Bundles, GitHub Actions, Docker, Helm, kind, conftest, checkov, gitleaks, Trivy, syft |

## Run it

Windows (PowerShell):

```powershell
./run.ps1 setup      # Python 3.11 environment and web dependencies
./run.ps1 test       # unit tests
./run.ps1 stack      # local plant stack: broker, historian, controller, gateway, consumer
./run.ps1 demo       # build the site data and open the site locally
```

Linux or macOS:

```bash
./run.sh setup
./run.sh test
./run.sh stack
./run.sh demo
```

The full data and model runs need the public datasets; `./run.sh data` downloads them (about 3.4 GB) and `./run.sh models` rebuilds features, models and results.

## Tests

Unit tests cover the alarm rule and its evaluation, the conformal threshold, reconciliation, the gateway's aggregation and budget, replay time, features, contracts, publishing safety, promotion and rollback, drift and error budgets, guardrails, the audit validator and the API. Integration tests run the controller, gateway, broker, landing, lakehouse and historian on fixtures. Infrastructure tests run `terraform validate`, tflint, checkov and the cost-guard policy tests. Agents are evaluated on recorded responses in CI.

## Further work

- More failure types and longer recordings.
- Retraining the early-warning model as failures are reported in the live replay.
- A second inspection candidate scored in shadow.

---

Developed by Reza Azad Gholami. MIT licence.
