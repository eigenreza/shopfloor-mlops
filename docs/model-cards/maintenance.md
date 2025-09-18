# Model card: maintenance alarms

## Purpose

Raise an alarm when a compressed-air unit's sensor readings move away from normal behavior, early enough for the maintenance team to plan a repair, with about one false alarm per week at most.

## Models

| Version | Approach | Alias |
|---|---|---|
| 1 | Rules: per-signal normal bands and the loaded share | champion |
| 2 | Anomaly model: isolation forest on window features | challenger (shadow) |
| 3 | Early warning: gradient boosting on window features, trained on one failure | none (exploratory) |

Input: one-minute aggregates of 7 analog and 8 digital signals, and window features over 15, 60 and 240 minutes (see [MLOps](../mlops.md)). Output: a health score per minute; higher means less normal. Alarms follow the rule in [MLOps](../mlops.md).

## Data

MetroPT-3 (2020): fitted on February and March, thresholds set on April, the 18 April failure used once as a check. Untouched tests: MetroPT-3 from May (three air leaks) and MetroPT2 (2022: one air leak, one oil leak). See [DATA_NOTICE](../../DATA_NOTICE.md).

## Evaluation

Failures warned (one by one, with lead time), false alarms per week with a 95% interval, alarm-minutes per week, share of time in alarm. Results: [README](../../README.md#results) and `results/maintenance/`. Explanations of the first alarm before each warned failure were checked against the failure type.

## Intended use

Decision support for maintenance planning: a warning prompts a check or a work-order draft that a person approves.

## Out of scope

Automatic shutdowns or any action without a person; safety functions (pressure relief, interlocks); machines other than compressed-air units without new data and new thresholds.
