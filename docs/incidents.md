# Incidents

Three incidents were injected on purpose, as the plan for this platform requires, plus one missed run. Each write-up says what happened, what the system did and what it cost against the [service-level objectives](monitoring-and-slos.md). The figures come from the run log of the local 15-minute schedule (`data/work/runlog.jsonl`) and from `results/incidents/serving_outage.json`; the Platform tab shows the same write-ups under "Details".

How they were injected:

```
python -m sfm.ops.local_cycle --loop 900 --inject "gateway_offline@5,gateway_offline@6,gateway_offline@7,malformed@9,skip@11"
python -m sfm.ops.incident_drill
```

## 1. Gateway offline for 45 minutes

**What happened.** On 22 November 2026 from 05:37 to 06:22 UTC the gateway's link was down for three 15-minute cycles. The controller kept producing data.

**What the system did.** Each cycle the gateway read the controller's history, built the one-minute messages and kept them in its outbox: 15, 30, then 45 messages waiting. When the link came back at 06:22 it sent all 60 waiting minutes, oldest first, in one cycle. Silver has every minute from 05:22 to 06:21 exactly once; nothing was lost or doubled.

| Cycle | Link | Messages waiting | Minutes arrived | Freshness at end of cycle | Delay of oldest minute delivered |
|---|---|---|---|---|---|
| 05:37 | down | 15 | 0 | 16 min | none delivered |
| 05:52 | down | 30 | 0 | 31 min | none delivered |
| 06:07 | down | 45 | 0 | 46 min | none delivered |
| 06:22 | up | 0 | 60 | 1 min | 60 min |

**What it cost.** Data delay: the worst hour was 60 minutes, under the 90-minute limit. No hour went bad, so no error budget was used. An outage longer than about 75 minutes would have used one hour of budget per hour over the limit (36 hours are allowed in 30 days).

**Runbook:** [Gateway offline](runbook.md#gateway-offline), [Data is late](runbook.md#data-is-late).

## 2. Malformed batch

**What happened.** At 06:37 one message with an oil temperature of 500 °C was sent next to the normal traffic.

**What the system did.** The contract check passed it (the shape was right), and Great Expectations failed it: oil temperature outside the plausible range of -20 to 120 °C. It went to the quarantine area with a report naming the check and the sequence number. The 15 good minutes in the same cycle landed normally. Silver, the features and the scores never saw it.

**What it cost.** Quality checks: one bad batch. Over a full 30-day window of about 2,900 batches that is 3.5% of the budget.

**Runbook:** [Batch quarantined at the landing](runbook.md#batch-quarantined-at-the-landing).

## 3. Serving endpoint outage

**What happened.** At 08:15 the model server behind the API was stopped, two requests were made while it was down, and it was started again. The server was MLflow's scoring server for the registered champion, which takes the same requests as a Databricks serving endpoint.

**What the system did.**

| Step | Answered by | Score | Time |
|---|---|---|---|
| server up | serving endpoint | 3.6036 | 0.15 s |
| server down | fallback copy in this service | 3.6036 | 2.2 s |
| server still down | fallback copy in this service | 3.6036 | 2.1 s |
| server back | serving endpoint | 3.6036 | 0.08 s |

The API said in every answer which path scored it. The ONNX copy gave the same score as the server. No request failed; answers were slower while the API waited for the refused connection.

**What it cost.** No objective covers scoring requests, and none failed.

**Runbook:** [Serving endpoint unavailable](runbook.md#serving-endpoint-unavailable).

## 4. Scheduled run missed

**What happened.** At 07:07 one 15-minute run did not start.

**What the system did.** The next run, at 07:22, picked up both periods from the gateway's checkpoint. Its oldest minute arrived 30 minutes after it was recorded. No data was lost.

**What it cost.** Scheduled runs: one of about 2,900 runs in 30 days, 1.7% of the budget.

**Runbook:** [Data is late](runbook.md#data-is-late).
