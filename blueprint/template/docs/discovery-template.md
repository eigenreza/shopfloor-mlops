# Discovery template: first workshop with a plant

A worksheet for a first workshop (half a day) with a plant that wants machine learning in production. Fill in one column per plant. The second column is filled in for the demo plant of this project.

## 1. Machines and data sources

| Question | Demo plant |
|---|---|
| Which machines matter most, and why? | the compressed-air unit: when it stops, every machine on compressed air stops |
| What controllers and protocols do they use (OPC UA, Modbus, vendor)? | a controller with an OPC UA server and a local history service |
| Which signals exist, at what rate, with what units? | 7 analog signals (pressures, oil temperature, motor current) and 8 digital signals, every 10 seconds |
| Where does history live today (historian, files, nothing)? | an on-premises historian (TimescaleDB), months of history |
| Is there an edge device or gateway? Network to the cloud? | an edge gateway with intermittent connectivity |
| What other data exists (maintenance logs, quality records, images)? | maintenance reports with failure start, end and repair time; product images from inspection cameras |

## 2. Current maintenance and quality practice

| Question | Demo plant |
|---|---|
| How are failures found today? | fixed alarm limits on single signals and operator rounds |
| How are repairs planned, and how much warning do they need? | planned repairs need about 2 hours' notice |
| How are parts inspected? | camera images checked by people at the end of the line |
| What does a false call-out cost, and an unplanned stop? | assumptions in [value estimate](value.md) |

## 3. Business goals and success measures

| Question | Demo plant |
|---|---|
| What would change if a breakdown were announced a day early? | repairs planned in a shift change instead of a line stop |
| How many false alarms per week can the maintenance team tolerate? | about one |
| How many good parts may inspection reject? | at most 5 in 100 at the default setting |
| How will success be measured, and on which period? | failures warned and false alarms per week on untouched periods, decided before looking |

## 4. Data access and security

| Question | Demo plant |
|---|---|
| Who owns the data, and what may leave the plant? | aggregated telemetry may leave; no personal data |
| How do devices authenticate? | device identity with short-lived certificates |
| Which cloud, which subscription, which rules on cost? | Azure, free tier only, enforced by a policy check |
| Who approves production changes? | one named reviewer per environment |

## 5. Target architecture

Controller to edge gateway to IoT hub to lakehouse (bronze, silver, gold) to models, with infrastructure as code, dev/test/prod environments, CI/CD with an approval before prod, monitoring with service-level objectives, and a model registry with controlled rollout. See [architecture](architecture.md).

## 6. First two deliverables with acceptance criteria

| Deliverable | Acceptance criteria |
|---|---|
| 1. Data path from one machine to the lakehouse, with quality checks | 95% of hours delivered within 90 minutes over 30 days; every batch checked against a versioned contract; failed batches quarantined with a report; the history before go-live migrated and reconciled day by day |
| 2. Alarm model for that machine, run in shadow first | rules and thresholds written down before looking at the test period; on the test period: failures warned one by one with lead time, false alarms per week with an interval; promoted only if no worse than the current practice on both |

## 7. Risks and open questions

| Question | Demo plant |
|---|---|
| Are there enough reported failures to evaluate? | few (five across two periods); results are shown one by one |
| Will the machine behave differently after a repair? | yes; the drift monitor watches for it |
| Who keeps the model running after handover? | runbooks, alerts and a weekly retraining check |
