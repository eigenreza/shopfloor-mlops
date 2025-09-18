# Decisions

The main design decisions and why they were taken.

| Decision | Why |
|---|---|
| Evaluation rules written before any test data was read; each test scored once | so the results cannot be tuned to the test periods |
| Thresholds set on April 2020 for at most one false alarm per week | a maintenance team can act on about one false alarm a week |
| Rules as the champion, the anomaly model as the challenger | Rules was the one approach that passed the independent April check; choosing by test results would leak the test sets into the deployment choice |
| One-minute aggregates from the gateway | one message per minute fits one metered block of the IoT hub's free quota and keeps every signal's shape (mean, minimum, maximum, last) |
| The controller answers history reads; the gateway reads history from its checkpoint | one code path for live running, scheduled bursts and catch-up after an outage, with no lost minutes |
| Bronze keeps the analog and digital blocks as JSON text | a new signal never breaks ingestion; Spark and DuckDB extract them with the same paths |
| Generated SQL for the pipeline and the feature table, checked by tests | training, scoring, local runs and Databricks run the same transformation |
| MetroPT2 reduced to the MetroPT-3 rate before aggregation | the frozen models see the same kind of input |
| Inspection: compact detector with a random projection and a coreset | the model and one bank stay small enough for the browser |
| Conformal thresholds for inspection | the promise on good parts rejected holds by construction for parts like the calibration parts |
| Short-lived device certificates instead of a stored device key | no long-lived device secret anywhere |
| Local runs on DuckDB | the same SQL as the pipeline without a local Spark installation |
| Agents evaluated on recorded responses in CI | the evaluation is repeatable and costs nothing per run |
| Site is static; the API is used only for the assistant, the sample-plant audit and uploads | the site keeps working when the API sleeps |
