# Glossary

Short explanations of the terms used on the site and in these documents.

## Compressed-air unit

A compressor, its motor, an air dryer and storage reservoirs. It keeps a network of pipes at a set pressure so that machines, valves and tools can run on compressed air. Many factories have one; when it stops, the machines that depend on it stop too.

## Air leak

An air leak is compressed air escaping through a damaged hose, seal, valve or fitting. The compressor has to run loaded more often and for longer to hold the pressure, pressure recovers more slowly after each draw, and the motor and oil run warmer. Small leaks waste energy; large leaks can make the unit unable to hold pressure, which stops the machines that depend on it.

## Oil leak

An oil leak is lubricating oil escaping from the compressor. The oil level drops and the oil temperature tends to rise because less oil carries the heat away. Running a compressor short of oil can damage it quickly.

## Health score

A number computed every minute from the machine's sensor readings. Higher means the readings are further from normal behavior. The site shows the score of the model that raises alarms.

## Threshold

The score above which the machine counts as abnormal. It was set once on data from before go-live so that normal operation gives at most about one false alarm per week, and then frozen.

## Persistence

An alarm is raised only when the score stays above the threshold for 10 minutes in a row. Single spikes are common in sensor data (a valve switching, a short pressure dip) and would cause many false alarms; requiring persistence keeps alarms for conditions that last.

## Lead time

How many hours before a reported failure started the first alarm came. A positive lead time means a warning before the failure; a negative one means the alarm came during the failure.

## False alarm

An alarm that is not followed by a reported failure within 48 hours and is not during a failure or its repair. Each false alarm costs a technician's time, and too many make people ignore alarms.

## Champion and challenger

The champion is the model in use: it raises the alarms. The challenger is a candidate scored on the same data at the same time (in shadow), whose alarms are logged but never shown as warnings. The challenger replaces the champion only if it is no worse on false alarms and on warned failures.

## Replay

The sensor data is a public recording from 2020. It is played back on today's clock as if the machine were running now, so dates on the site are replay dates. Details show the original dataset date for every event.

## Conformal threshold

The threshold of the inspection model is chosen from scores of good parts that the model did not learn from, with a small correction for the number of parts, so that at most a stated share of good parts (for example 5 in 100) is rejected.

## Lakehouse

A data platform that stores raw files and clean tables in one place. Bronze holds data as it arrived, silver holds it cleaned and checked, gold holds tables ready for models and reports.
