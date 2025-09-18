"""Model and prompt registry (MLflow): tracking, registration, aliases and rollback drills.

Locally the registry is a SQLite store under data/work/mlflow; on Databricks the same code
registers to Unity Catalog (set MLFLOW_TRACKING_URI=databricks and
MLFLOW_REGISTRY_URI=databricks-uc, with three-level model names).

  python -m sfm.ml.registry register     log and register models and prompts, set aliases
  python -m sfm.ml.registry drill        model rollback and prompt rollback, recorded once
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

import joblib
import mlflow
import numpy as np
import pandas as pd
from mlflow.models import infer_signature
from mlflow.tracking import MlflowClient

from sfm.features.sql import feature_names
from sfm.ml.approaches import RULE_DUTY, RULE_SIGNALS
from sfm.monitoring.promotion import AliasLog

ROOT = Path(__file__).resolve().parents[3]
WORK = ROOT / "data" / "work"
RESULTS = ROOT / "results"
PREFIX = os.environ.get("SFM_MODEL_PREFIX", "")  # e.g. "workspace.sfm_dev." on Databricks
EXPERIMENTS = os.environ.get("SFM_EXPERIMENT_ROOT", "")  # e.g. /Users/<user>/shopfloor-mlops on Databricks
STATE = Path(os.environ.get("SFM_STATE_DIR", WORK / "state"))
MAINT = f"{PREFIX}maintenance_model"
INSP = f"{PREFIX}inspection_model"
# The models carry the project code with them (code_paths) and list their own packages, so a
# serving container installs only public packages.
CODE = [str(ROOT / "src" / "sfm")]
MAINT_REQS = ["mlflow==3.18.0", "cloudpickle==3.1.3", "numpy==2.4.6", "pandas==3.1.1",
              "scikit-learn==1.9.1", "lightgbm==4.7.0", "joblib==1.6.0", "scipy==1.17.1"]
INSP_REQS = ["mlflow==3.18.0", "cloudpickle==3.1.3", "numpy==2.4.6", "pandas==3.1.1",
             "pillow==13.0.0", "onnxruntime==1.32.0"]


def _setup():
    if not os.environ.get("MLFLOW_TRACKING_URI"):
        d = WORK / "mlflow"
        d.mkdir(parents=True, exist_ok=True)
        mlflow.set_tracking_uri(f"sqlite:///{(d / 'mlflow.db').as_posix()}")
        mlflow.set_registry_uri(f"sqlite:///{(d / 'mlflow.db').as_posix()}")
    mlflow.set_experiment(f"{EXPERIMENTS}/shopfloor-maintenance" if EXPERIMENTS else "shopfloor-maintenance")


class MaintenanceModel(mlflow.pyfunc.PythonModel):
    """Scores window features; output column 'score' (higher means less normal)."""

    def load_context(self, context):
        self.model = joblib.load(context.artifacts["model"])

    def predict(self, context, model_input: pd.DataFrame, params=None):
        return pd.DataFrame({"score": self.model.score(model_input)})


class InspectionModel(mlflow.pyfunc.PythonModel):
    """Input columns: product, image (base64 JPEG or PNG). Output: score, verdict at Balanced."""

    def load_context(self, context):
        from sfm.api.inspection import Inspector

        self.inspector = Inspector(Path(context.artifacts["model_dir"]))

    def predict(self, context, model_input: pd.DataFrame, params=None):
        import base64

        rows = []
        for product, img in zip(model_input["product"], model_input["image"]):
            r = self.inspector.score(product, base64.b64decode(img))
            rows.append({"score": r["score"], "verdict": r["verdict"]})
        return pd.DataFrame(rows)


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def register() -> dict:
    _setup()
    client = MlflowClient()
    feats = pd.read_parquet(WORK / "features" / "metropt3.parquet").head(200)
    cols = list(dict.fromkeys(feature_names() + RULE_SIGNALS + [RULE_DUTY]))
    example = feats[cols].head(5)
    frozen = json.loads((RESULTS / "maintenance" / "frozen.json").read_text())
    data_version = {"features_sha": _sha(WORK / "features" / "metropt3.parquet"),
                    "minutes_sha": _sha(WORK / "minutes" / "metropt3.parquet")}
    versions = {}
    for name in ("rules", "anomaly", "early"):
        path = WORK / "models" / "maintenance" / f"{name}.joblib"
        with mlflow.start_run(run_name=f"maintenance-{name}") as run:
            mlflow.log_params({"approach": name, "threshold": frozen["approaches"][name]["threshold"],
                               "persistence_min": 10, "quiet_min": 60, "seed": 42,
                               "code_version": frozen["code_version"], **data_version})
            for which in ("test2020", "test2022"):
                r = json.loads((RESULTS / "maintenance" / f"{which}.json").read_text())["approaches"][name]
                mlflow.log_metrics({f"{which}_failures_warned": r["failures_warned"],
                                    f"{which}_false_alarms_per_week": r["false_alarms_per_week"]})
            m = joblib.load(path)
            sig = infer_signature(example, pd.DataFrame({"score": m.score(example)}))
            info = mlflow.pyfunc.log_model(name="model", python_model=MaintenanceModel(),
                                           artifacts={"model": str(path)}, signature=sig,
                                           input_example=example, registered_model_name=MAINT,
                                           code_paths=CODE, pip_requirements=MAINT_REQS)
            versions[name] = int(info.registered_model_version)
            client.set_model_version_tag(MAINT, str(versions[name]), "approach", name)
            client.set_model_version_tag(MAINT, str(versions[name]), "run_id", run.info.run_id)
    client.set_registered_model_alias(MAINT, "champion", versions["rules"])
    client.set_registered_model_alias(MAINT, "challenger", versions["anomaly"])
    log = AliasLog(STATE / "aliases.json")
    log.set(MAINT, "champion", versions["rules"], "initial: Rules passed the independent April check")
    log.set(MAINT, "challenger", versions["anomaly"], "initial: scored in shadow")

    mlflow.set_experiment(f"{EXPERIMENTS}/shopfloor-inspection" if EXPERIMENTS else "shopfloor-inspection")
    with mlflow.start_run(run_name="inspection-patchcore"):
        summary = json.loads((RESULTS / "inspection" / "summary.json").read_text())
        for p, r in summary["products"].items():
            mlflow.log_metrics({f"{p}_image_auroc": r["image_auroc"], f"{p}_pixel_aupro": r["pixel_aupro_0.3"]})
        sig = infer_signature(pd.DataFrame({"product": ["pcb1"], "image": ["<base64 JPEG or PNG>"]}),
                              pd.DataFrame({"score": [0.5], "verdict": ["good"]}))
        info = mlflow.pyfunc.log_model(name="model", python_model=InspectionModel(),
                                       artifacts={"model_dir": str(ROOT / "models")},
                                       signature=sig, registered_model_name=INSP,
                                       code_paths=CODE, pip_requirements=INSP_REQS)
    mv = client.get_model_version(INSP, info.registered_model_version)
    client.set_registered_model_alias(INSP, "champion", int(mv.version))
    log.set(INSP, "champion", int(mv.version), "initial")

    prompts = {}
    for name in ("assistant_system", "audit_system"):
        text = (ROOT / "prompts" / f"{name}.md").read_text(encoding="utf-8")
        pv = mlflow.genai.register_prompt(name=f"{PREFIX}sfm_{name}", template=text, commit_message="initial version")
        mlflow.genai.set_prompt_alias(f"{PREFIX}sfm_{name}", alias="production", version=pv.version)
        prompts[name] = pv.version
        log.set(f"{PREFIX}sfm_{name}", "production", pv.version, "initial")
    out = {"maintenance": versions, "inspection": int(mv.version), "prompts": prompts}
    (RESULTS / "registry").mkdir(parents=True, exist_ok=True)
    (RESULTS / "registry" / "registered.json").write_text(json.dumps(out, indent=1) + "\n")
    return out


def drill() -> dict:
    """Rollback drills, each run once and recorded: model alias and prompt alias."""
    _setup()
    client = MlflowClient()
    log = AliasLog(STATE / "aliases.json")
    reg = json.loads((RESULTS / "registry" / "registered.json").read_text())
    # model: a mistaken promotion of the early-warning model, then the alias moved back
    bad = reg["maintenance"]["early"]
    client.set_registered_model_alias(MAINT, "champion", bad)
    log.set(MAINT, "champion", bad, "drill: simulated mistaken promotion")
    back = log.rollback(MAINT, "champion", "drill: rollback to the previous champion")
    client.set_registered_model_alias(MAINT, "champion", back)
    served = client.get_model_version_by_alias(MAINT, "champion").version
    # prompt: a candidate version promoted, then rolled back
    name = "sfm_assistant_system"
    before = mlflow.genai.load_prompt(f"prompts:/{name}@production").version
    text = (ROOT / "prompts" / "assistant_system.md").read_text(encoding="utf-8")
    cand = mlflow.genai.register_prompt(name=name, template=text + "\n- Keep answers under three sentences.",
                                        commit_message="candidate: shorter answers (drill)")
    mlflow.genai.set_prompt_alias(name, alias="candidate", version=cand.version)
    mlflow.genai.set_prompt_alias(name, alias="production", version=cand.version)
    log.set(name, "production", cand.version, "drill: candidate promoted")
    prev = log.rollback(name, "production", "drill: rollback to the previous prompt")
    mlflow.genai.set_prompt_alias(name, alias="production", version=prev)
    loaded = mlflow.genai.load_prompt(f"prompts:/{name}@production")
    out = {"model": {"mistaken": bad, "rolled_back_to": int(back), "serving_alias_now": int(served)},
           "prompt": {"candidate": cand.version, "rolled_back_to": prev, "loaded_version_now": loaded.version}}
    ok = int(served) == reg["maintenance"]["rules"] and loaded.version == before
    out["passed"] = ok
    (RESULTS / "registry" / "drills.json").write_text(json.dumps(out, indent=1) + "\n")
    return out


def promote_prompt(name: str, reason: str) -> dict:
    """Registers prompts/<name>.md as a new version and points the production alias at it."""
    _setup()
    full = f"{PREFIX}sfm_{name}"
    text = (ROOT / "prompts" / f"{name}.md").read_text(encoding="utf-8")
    pv = mlflow.genai.register_prompt(name=full, template=text, commit_message=reason)
    mlflow.genai.set_prompt_alias(full, alias="production", version=pv.version)
    AliasLog(STATE / "aliases.json").set(full, "production", pv.version, reason)
    loaded = mlflow.genai.load_prompt(f"prompts:/{full}@production")
    return {"prompt": full, "version": pv.version, "production_now": loaded.version, "reason": reason}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("cmd", choices=["register", "drill", "promote-prompt"])
    p.add_argument("--prompt", default="assistant_system")
    p.add_argument("--reason", default="promoted after the evaluation gate")
    a = p.parse_args()
    out = (register() if a.cmd == "register" else drill() if a.cmd == "drill"
           else promote_prompt(a.prompt, a.reason))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    np.random.seed(42)
    main()
