# Runbook

One entry per alert type: what it means, how to check, how to fix, how to confirm. Alerts are written to the published `alerts.json` and fail the workflow run that raised them, so the repository owner is notified by GitHub. The Platform tab shows open alerts.

## Data is late

**Means:** the newest minute in the clean (silver) table is older than the stage limit (90 minutes from sensor to score).

**Check:** Platform, Pipelines: which arrow shows the delay. In GitHub Actions, the last runs of the replay workflow (every 15 minutes) and in Databricks the last runs of the hourly Lakeflow Jobs run.

**Fix:** if replay runs were skipped or late, the next run catches up from the checkpoint by itself; dispatch the replay workflow by hand to catch up now. If the hourly run failed, see "Pipeline run failed".

**Confirm:** the Pipelines view shows "All stages fresh" and the delay at each arrow is under its limit.

## Pipeline run failed

**Means:** a Lakeflow Jobs run or a scheduled GitHub Actions run ended with an error.

**Check:** the failing task and its error message in the run page; `alerts.json` names the run and the step.

**Fix:** fix the cause (most often a quota of the free workspace or a changed input), then repair the run (Databricks: "Repair run") or dispatch the workflow again. Every step is idempotent and can be rerun for a date range.

**Confirm:** the next scheduled run succeeds and the run-success objective on Platform recovers.

## Batch quarantined at the landing

**Means:** a telemetry batch failed the data contract or a Great Expectations check and was written to `quarantine/` instead of `landing/`.

**Check:** the `.report.json` next to the quarantined file lists every failed check and the sequence numbers of the messages.

**Fix:** if the gateway sent malformed data, fix the gateway and resend from its outbox (it keeps messages until acknowledged). If the check was wrong, change the contract with a new version and reprocess the batch by copying it back to `landing/`.

**Confirm:** the quality table shows the batch passed, and silver has no missing minutes for that period.

## Quality check failed in the pipeline

**Means:** a pipeline expectation or a dbt test failed.

**Check:** the pipeline's event log (expectation counts per run) or the dbt run results in the daily run.

**Fix:** dropped rows are already kept out of silver; investigate the source minutes. A failed dbt test blocks the publish step until fixed.

**Confirm:** the daily run passes `dbt build`.

## Gateway offline

**Means:** no message from the gateway for longer than its send period, while the controller has data.

**Check:** the device twin's reported properties (buffer depth, last send) through the API's status endpoint or in the hub.

**Fix:** restore the network or restart the gateway. It reads the controller's history from its checkpoint and sends everything it missed, oldest first, within the daily message budget.

**Confirm:** buffer depth returns to 0 and silver has no new gap for the outage period.

## Consumer stopped while reading (local broker)

**Means:** the consumer crashed after the local broker delivered messages but before it landed them. The local MQTT path acknowledges on receipt, so those minutes are missing from landing. (The cloud path keeps its Event Hubs checkpoint until after landing, so it repeats a batch instead.)

**Check:** silver shows a gap for minutes the gateway reported as sent.

**Fix:** restart the consumer, then resend the range from the gateway's outbox: `python -m sfm.edge.gateway --once --resend-from 2026-12-01T10:00:00Z`. Landing file names and silver's de-duplication make the resend safe.

**Confirm:** the gap is gone from silver.

## Daily message budget reached

**Means:** the gateway refused to send because the day's metered blocks reached the configured budget (below the Free tier's 8,000 messages).

**Check:** `budget_refused_blocks` in the device twin.

**Fix:** nothing urgent: messages stay in the outbox and are sent after midnight UTC. If it repeats, check message size and send frequency.

**Confirm:** refused blocks are 0 the next day.

## Databricks credential expiring

**Means:** the weekly check found that the credential the scheduled runs use expires within 14 days. When it expires, scheduled runs fail and the site keeps showing the last published data.

**Check:** the weekly run's credentials step lists each credential with its expiry date.

**Fix:** create a new credential (a service principal secret or a personal access token) and replace the repository secret `DATABRICKS_TOKEN` and the `TF_VAR_databricks_token` used for Terraform; then revoke the old one.

**Confirm:** dispatch the replay workflow; it succeeds, and the next weekly check passes.

## Serving endpoint unavailable

**Means:** the model-serving endpoint did not answer within 8 seconds.

**Check:** the API answer says "fallback copy in this service". The endpoint scales to zero and can take minutes to wake.

**Fix:** nothing for visitors: the API scores with its ONNX copy of the champion. If the endpoint stays down, redeploy the bundle.

**Confirm:** an on-demand score shows "serving endpoint" as its source.

## Input or score drift

**Means:** the population stability index of a feature or of the score passed 0.25 over the last week.

**Check:** Platform, Models: drift per feature. After a repair the machine often behaves differently; compare with the maintenance dates.

**Fix:** the weekly check retrains the challenger when drift crosses the threshold; promotion follows the rule (no more false alarms, no fewer warned failures).

**Confirm:** the next weekly check logs its decision.

## Alarm rate too high

**Means:** more than 3 alarms in a week, three times the target rate.

**Check:** the alarm list and explanations; a drifting sensor or a regime change after maintenance are common causes.

**Fix:** check the machine first. Thresholds are only changed through a new model version, never in place.

**Confirm:** the alarm rate returns under target, or the new version's evaluation is logged.

## Rollback

**Bundle:** redeploy the previous bundle version: dispatch the delivery workflow with the previous commit as `ref`.

**Model:** move the `champion` alias back to the previous version (the alias log keeps every move).

**Prompt:** move the `production` alias of the prompt back to the previous version.

**Container image:** `helm rollback` to the previous release revision (exercised in CI on kind).
