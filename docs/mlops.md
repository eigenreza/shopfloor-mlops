# MLOps: predictive maintenance

## Test design

- **Development:** the MetroPT-3 recording up to 30 April 2020. Models are fitted on February and March; thresholds are set on April; the 18 April air leak is used once to check the alarm rule, never to tune.
- **Untouched test 1:** MetroPT-3 from 1 May 2020 (three reported air leaks).
- **Untouched test 2:** MetroPT2, a later period of the same kind of machine in 2022 (one air leak, one oil leak), mapped to the same signals and rate and scored with the frozen models and thresholds.
- Each test was scored once. The scoring log (`results/maintenance/scoring_log.json`) refuses a second scoring unless a reason is given, and keeps both.

The rules below were written before any test data was read.

## Alarm rule

- An alarm starts when the score stays above its threshold for 10 consecutive minutes and clears after 60 minutes at or below it. Missing minutes neither extend nor clear an alarm; a data gap longer than 60 minutes ends it.
- A failure counts as warned if an alarm starts up to 48 hours before its reported start or during it. Lead time is the time from the first such alarm to the failure's start.
- False alarms are counted only outside each failure's 48-hour horizon, its window and its repair period (to the reported maintenance time, or 24 hours when none is reported).
- Thresholds: the lowest value that gave at most one false alarm per week on April 2020.
- False alarms per week carry a 95% interval from resampling calendar weeks (2,000 resamples).

## Approaches

| Approach | What it is |
|---|---|
| Rules | per-signal normal bands from the 0.5% and 99.5% quantiles of February and March, plus the share of time the compressor runs loaded; score = the largest band exceedance in units of the band's width |
| Anomaly model | an isolation forest on the window features, trained on normal data only |
| Early warning | a classification model: gradient boosting (LightGBM) on window features, trained to recognise the 48 hours before and during the one failure in the development period; exploratory, because one failure is very little to learn from |

## Features

The feature table (dbt model `gold_features`) has, for windows of 15, 60 and 240 minutes: per analog signal the mean, standard deviation, minimum, maximum and slope; the share of time loaded, the number of load starts, the average loaded period and the time between load starts (how fast pressure recovers); switching counts of five digital signals; the share of time the low-pressure and oil-level switches are active; and data coverage. Training and scoring use the same SQL (see [data pipeline](data-pipeline.md)).

## Results

The results are in the [README](../README.md#results) and on the site's Machine health tab, generated from `results/maintenance/`. Explanations of the first alarm before each warned failure (`results/maintenance/explanations.json`) were checked against the failure type: air leaks should involve pressures or compressor duty, the oil leak oil temperature or level.

## Champion, challenger, shadow

- **Champion:** the model in use; it raises the alarms. Rules, chosen on development evidence only: it was the one approach that passed the independent April check.
- **Challenger:** the anomaly model, scored on the same windows at the same time (in shadow). Its scores and alarms are logged in a separate table and never shown as warnings.
- The early-warning model is registered without an alias.

## Registry

Models are logged to MLflow with their parameters, metrics, data versions (checksums of the feature and minute tables) and code version, a signature and an input example, and registered as versions of `maintenance_model` with the aliases `champion` and `challenger`. On Databricks the registry is Unity Catalog (`<catalog>.<schema>.maintenance_model`). Every alias move is also written to an alias log, so the previous version is always known.

## Scoring

- **Batch scoring** (a PySpark task in the hourly Lakeflow Jobs run) writes champion scores and alarms; shadow scoring writes challenger scores to a separate table.
- **On demand:** the API asks the serving endpoint (CPU, scales to zero) and falls back to its ONNX copy of the champion when the endpoint is cold or down, and says which one answered.

## Monitoring

- Input drift: population stability index (PSI) of key features over the last week against the training data, in words: stable (below 0.1), moderate shift (0.1 to 0.25), large shift (above 0.25).
- Score drift, alarm rate per week, and alarm precision once failure reports for the period are in.
- Repairs change how the machine behaves; the drift monitor is expected to see them. That is part of the story, not a defect to hide.

## Retraining and promotion

A weekly check retrains the challenger when drift crosses the threshold, or monthly. The challenger replaces the champion only if, on the latest labeled data, it has no more false alarms per week and warns of no fewer failures; without reported failures in the period the champion stays. Every decision is logged and shown on the Platform tab.

## Rollback

Moving the `champion` alias back to the previous version rolls the model back; the serving endpoint and the batch scoring read the alias. The drill was run once: a mistaken promotion was reverted and the served version checked (`results/registry/drills.json`).

## Model card

See [model card: maintenance](model-cards/maintenance.md).
