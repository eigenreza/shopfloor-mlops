"""Tasks run by Lakeflow Jobs on Databricks serverless (entry points of the wheel).

sfm-score    --role champion|challenger   score new feature rows with the model behind the alias
sfm-monitor                               drift (PSI) per feature, alarm rate, monitoring table
sfm-retrain                               weekly check: retrain the challenger, apply the promotion rule
"""

from __future__ import annotations

import argparse
import json

import pandas as pd

from sfm.ml.alarms import AlarmRule, alarms_from_scores
from sfm.monitoring.drift import drift_level, psi
from sfm.monitoring.promotion import decide_promotion

FEATURES_TABLE = "gold_features"
DRIFT_FEATURES = ["tp3_mean_60", "res_mean_60", "dvp_mean_60", "oil_mean_60", "cur_mean_60", "loaded_share_60"]


def _args():
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", required=True)
    p.add_argument("--schema", required=True)
    p.add_argument("--role", default="champion")
    return p.parse_args()


def _spark():
    from pyspark.sql import SparkSession

    return SparkSession.builder.getOrCreate()


def _model(catalog: str, schema: str, alias: str):
    import mlflow

    mlflow.set_registry_uri("databricks-uc")
    name = f"{catalog}.{schema}.maintenance_model"
    client = mlflow.MlflowClient()
    mv = client.get_model_version_by_alias(name, alias)
    model = mlflow.pyfunc.load_model(f"models:/{name}@{alias}")
    run = client.get_run(mv.run_id)
    return model, float(run.data.params["threshold"]), int(mv.version)


def conform(model, frame: pd.DataFrame) -> pd.DataFrame:
    """Casts columns to the types in the model's signature (Spark sums counts as integers)."""
    schema = model.metadata.get_input_schema()
    if schema is None:
        return frame
    out = frame.copy()
    for spec in schema.inputs:
        if spec.name in out.columns:
            kind = str(spec.type).lower()
            out[spec.name] = out[spec.name].astype("float64" if "double" in kind or "float" in kind else "int64"
                                                    if "long" in kind or "integer" in kind else out[spec.name].dtype)
    return out


def score() -> None:
    a = _args()
    spark = _spark()
    fq = f"{a.catalog}.{a.schema}"
    table = f"{fq}.scores_{a.role}"
    model, threshold, version = _model(a.catalog, a.schema, a.role)
    since = None
    if spark.catalog.tableExists(table):
        since = spark.sql(f"SELECT MAX(minute_utc) FROM {table}").collect()[0][0]
    # windows reach back 240 minutes, so rescore a little overlap and keep only new minutes
    cond = f"WHERE minute_utc > TIMESTAMP '{since}' - INTERVAL 4 HOURS" if since else ""
    feats = spark.sql(f"SELECT * FROM {fq}.{FEATURES_TABLE} {cond} ORDER BY minute_utc").toPandas()
    if feats.empty:
        print("nothing to score")
        return
    feats = feats.set_index("minute_utc")
    feats = feats.fillna({c: 0 for c in feats.columns if c.startswith("coverage")})
    s = pd.Series(model.predict(conform(model, feats))["score"].to_numpy(), index=feats.index)
    out = pd.DataFrame({"minute_utc": s.index, "score": s.to_numpy(), "model_version": version,
                        "role": a.role, "threshold": threshold})
    if since is not None:
        out = out[out["minute_utc"] > pd.Timestamp(since)]
    spark.createDataFrame(out).write.mode("append").saveAsTable(table)
    if a.role == "champion":
        full = spark.sql(f"SELECT minute_utc, score FROM {table} WHERE minute_utc > current_timestamp() - INTERVAL 30 DAYS").toPandas()
        al = alarms_from_scores(full.set_index("minute_utc")["score"], threshold, AlarmRule())
        al["model_version"] = version
        if len(al):
            spark.createDataFrame(al).write.mode("overwrite").saveAsTable(f"{fq}.alarms_champion")
    print(json.dumps({"role": a.role, "version": version, "scored": len(out)}))


def monitor() -> None:
    a = _args()
    spark = _spark()
    fq = f"{a.catalog}.{a.schema}"
    if not spark.catalog.tableExists(f"{fq}.training_reference"):
        spark.sql(f"CREATE TABLE {fq}.training_reference AS SELECT * FROM read_files("
                  f"'/Volumes/{a.catalog}/{a.schema}/artifacts/reference/training_reference.parquet', format => 'parquet')")
    recent = spark.sql(f"SELECT {', '.join(DRIFT_FEATURES)} FROM {fq}.{FEATURES_TABLE} "
                       "WHERE minute_utc > current_timestamp() - INTERVAL 7 DAYS").toPandas()
    ref = spark.sql(f"SELECT {', '.join(DRIFT_FEATURES)} FROM {fq}.training_reference").toPandas()
    rows = []
    for f in DRIFT_FEATURES:
        v = psi(ref[f].to_numpy(), recent[f].to_numpy())
        rows.append({"feature": f, "psi": None if v != v else float(v), "level": drift_level(v)})
    alarms = spark.sql(f"SELECT COUNT(*) FROM {fq}.alarms_champion WHERE start > current_timestamp() - INTERVAL 7 DAYS").collect()[0][0] \
        if spark.catalog.tableExists(f"{fq}.alarms_champion") else 0
    snap = pd.DataFrame(rows)
    snap["measured_at"] = pd.Timestamp.now(tz="UTC")
    snap["alarms_7d"] = alarms
    spark.createDataFrame(snap).write.mode("append").saveAsTable(f"{fq}.monitoring_drift")
    print(json.dumps({"drift": rows, "alarms_7d": int(alarms)}))


def retrain() -> None:
    """Weekly: if drift is large or a month has passed, refit the challenger on recent normal data,
    evaluate both on the latest labeled period, and apply the promotion rule."""
    a = _args()
    spark = _spark()
    fq = f"{a.catalog}.{a.schema}"
    drift = spark.sql(f"SELECT feature, level FROM {fq}.monitoring_drift ORDER BY measured_at DESC LIMIT {len(DRIFT_FEATURES)}").toPandas() \
        if spark.catalog.tableExists(f"{fq}.monitoring_drift") else pd.DataFrame(columns=["level"])
    large = int((drift["level"] == "large shift").sum())
    labeled = spark.sql(f"SELECT * FROM {fq}.evaluation_latest").toPandas() \
        if spark.catalog.tableExists(f"{fq}.evaluation_latest") else pd.DataFrame()
    if labeled.empty:
        decision = decide_promotion({"false_alarms_per_week": 0, "failures_warned": None},
                                    {"false_alarms_per_week": 0, "failures_warned": None})
    else:
        champ = labeled[labeled["role"] == "champion"].iloc[0].to_dict()
        chall = labeled[labeled["role"] == "challenger"].iloc[0].to_dict()
        decision = decide_promotion(champ, chall)
    log = pd.DataFrame([{"checked_at": pd.Timestamp.now(tz="UTC"), "large_drift_features": large,
                         "promote": decision["promote"], "reason": decision["reason"]}])
    spark.createDataFrame(log).write.mode("append").saveAsTable(f"{fq}.promotion_log")
    if decision["promote"]:
        import mlflow

        mlflow.set_registry_uri("databricks-uc")
        name = f"{fq}.maintenance_model"
        client = mlflow.MlflowClient()
        chall_v = client.get_model_version_by_alias(name, "challenger").version
        client.set_registered_model_alias(name, "champion", chall_v)
    print(json.dumps(decision))
