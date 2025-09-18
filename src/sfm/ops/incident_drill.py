"""Serving-endpoint outage drill: the API scores on the model server, the server goes down, the API
falls back to its ONNX copy of the champion and says so, the server comes back.

The model server is MLflow's scoring server for the registered champion (the same request and
response format as a Databricks serving endpoint). Each step is recorded with its time and the
source the API reported, in results/incidents/serving_outage.json.

Run: python -m sfm.ops.incident_drill
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "results" / "incidents" / "serving_outage.json"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(port: int) -> subprocess.Popen:
    env = dict(os.environ)
    db = (ROOT / "data" / "work" / "mlflow" / "mlflow.db").as_posix()
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")  # server's own launcher
    env.update({"MLFLOW_TRACKING_URI": f"sqlite:///{db}", "MLFLOW_REGISTRY_URI": f"sqlite:///{db}"})
    cmd = [sys.executable, "-m", "mlflow", "models", "serve", "-m", "models:/maintenance_model@champion",
           "--env-manager", "local", "-h", "127.0.0.1", "-p", str(port)]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(120):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/ping", timeout=1).status_code == 200:
                return proc
        except httpx.HTTPError:
            pass
        time.sleep(1)
    proc.kill()
    raise RuntimeError("model server did not start")


def stop_server(proc: subprocess.Popen) -> None:
    if sys.platform == "win32":  # the server runs worker processes; end the whole tree
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    else:
        proc.terminate()
    proc.wait(timeout=30)


def main() -> None:
    port = _free_port()
    os.environ["SFM_SERVING_URL"] = f"http://127.0.0.1:{port}/invocations"
    os.environ["SFM_SERVING_TOKEN"] = "local-drill"  # the local server ignores it
    import joblib
    from fastapi.testclient import TestClient

    from sfm.api import main as api
    from sfm.features.sql import feature_names
    from sfm.ml.approaches import RULE_DUTY, RULE_SIGNALS

    # one minute of window features, as the registered model's signature lists them; the minute
    # with the highest champion score, so a matching score from both paths means something
    cols = list(dict.fromkeys(feature_names() + RULE_SIGNALS + [RULE_DUTY]))
    feats = pd.read_parquet(ROOT / "data" / "work" / "features" / "metropt3.parquet")
    feats = feats.dropna(subset=[c for c in cols if "slope" not in c])
    rules = joblib.load(ROOT / "data" / "work" / "models" / "maintenance" / "rules.joblib")
    row = feats.iloc[int(rules.score(feats).argmax())]
    body = {"features": {c: float(row[c]) for c in cols if pd.notna(row[c])}}
    client = TestClient(api.app)
    steps = []

    def call(step: str) -> None:
        t = time.time()
        r = client.post("/score", json=body)
        j = r.json()
        steps.append({"step": step, "at": pd.Timestamp.now(tz="UTC").isoformat(), "http": r.status_code,
                      "source": j.get("source"), "score": round(j["score"], 6) if "score" in j else None,
                      "seconds": round(time.time() - t, 2)})
        print(json.dumps(steps[-1]), flush=True)

    proc = start_server(port)
    call("server up")
    stop_server(proc)
    call("server down")
    call("server still down")
    proc = start_server(port)
    call("server back")
    stop_server(proc)
    up = [s["score"] for s in steps if s["source"] == "serving endpoint"]
    down = [s["score"] for s in steps if s["source"] and "fallback" in s["source"]]
    result = {"drill": "serving-endpoint outage", "steps": steps,
              "requests_failed": sum(1 for s in steps if s["http"] != 200),
              "score_difference_fallback_vs_server": round(abs(up[0] - down[0]), 6) if up and down else None}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "steps"}))


if __name__ == "__main__":
    main()
