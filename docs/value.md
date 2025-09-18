# Value estimate

A way to see how the test results translate into money under stated, adjustable assumptions. It is not a promise: five reported failures are too few for firm conclusions.

## Formula

For each approach and test period:

- value of warnings = for each warned failure, the cost of an unplanned stop (half of it if the warning came less than the planning time ahead)
- cost of false alarms = number of false alarms x cost of a false call-out
- net value per year = (value of warnings - cost of false alarms) x 52 / weeks of counted time

## Assumptions

| Assumption | Value | Change it in |
|---|---|---|
| Cost of an unplanned stop | 40,000 NOK | `sfm/ml/explain.py`, `ASSUMPTIONS` |
| Cost of a false call-out | 2,500 NOK | same |
| Warning needed to plan a repair | 2 hours | same |

Run `python -m sfm.ml.explain` after changing them; the results go to `results/maintenance/value.json` and the Machine health tab's details.

## Results

The current numbers are in `results/maintenance/value.json` and under "Details" on the Machine health tab, for each approach and both test periods. With these assumptions, an approach that warns of most failures with a few hours' notice is worth far more than it costs in false call-outs; an approach that raises many false alarms and warns late can be worth less than nothing.
