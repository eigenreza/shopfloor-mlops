# Monitoring and service levels

## Freshness per stage

| Stage | Limit | Why this limit |
|---|---|---|
| controller to gateway | 5 minutes | the gateway reads the controller in every burst |
| gateway to IoT hub | 20 minutes | bursts run every 15 minutes; a late start can add a few minutes |
| IoT hub to raw (landing) | 20 minutes | the consumer runs right after the gateway in the same burst |
| raw to clean (silver) | 70 minutes | the pipeline runs hourly |
| clean to features | 70 minutes | features are built in the same hourly run |
| features to scores | 70 minutes | scoring follows features in the same run |
| scores to site | 25 hours | the site is refreshed daily |

The Platform tab computes freshness in the browser against the current time, so a stale page still shows "Data is late" when the data stops arriving, whatever the stored status says.

## Data quality

- Landing: contract checks and the Great Expectations suite per batch; failed batches go to quarantine with a report.
- Pipeline: expectations on silver (rows dropped or counted per run).
- Gold: dbt tests and source freshness.
- One published quality table lists each check, its layer, the last result and the failures in the last 7 days.

## Pipeline failures

A failed Lakeflow Jobs run or scheduled workflow fails the workflow (GitHub notifies the repository owner) and is written to `alerts.json` with the failing step and a link to the runbook entry.

## Model and agent monitoring

- Maintenance: population stability index per feature, score drift, alarms per week, alarm precision once failure reports are in.
- Inspection: false-reject rate on the replayed line.
- Agents: success rate, refusals, tool errors, latency and token use; never the question text.

## Service-level objectives

| Objective | Target | Window |
|---|---|---|
| Data delay from sensor to score | 95% of hours under 90 minutes | 30 days |
| Scheduled runs | 98% succeed | 30 days |
| Quality checks at the landing | 99% of batches pass | 30 days |

The error budget is the allowed share of bad events; the Platform tab shows how much is left. When a budget is spent, it says so in one line: "The data-delay budget for the last 30 days is used up."

## Delivery time

The time from a reading to its score is measured per run, from the oldest minute that reached the clean table in that run to the end of the run. Freshness is the age of the newest scored minute at the end of each run, so an outage shows while nothing arrives, not only when the backlog lands. For the data-delay objective each hour counts the worse of the two; the distribution is on the Platform tab.

## Incidents

See [incidents](incidents.md) and the [runbook](runbook.md).
