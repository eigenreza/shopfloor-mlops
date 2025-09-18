"""HTTP API for the site: machine status, scores, on-demand scoring, image inspection,
catalogue search and the two agents.

The static site works without this service. Only the assistant, the audit of the sample
plant and image uploads call it. CORS allows the site's origin only.

Run locally: uvicorn sfm.api.main:app --port 8000
"""

from __future__ import annotations

import json
import os
import time
from functools import lru_cache
from pathlib import Path

import httpx
import numpy as np
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from sfm.api.guard import RateLimiter, visitor_key
from sfm.common.paths import repo_root

VERSION = "0.1.0"
DATA_URL = os.environ.get("SFM_DATA_URL", "https://eigenreza.github.io/shopfloor-mlops/data/")
DATA_DIR = os.environ.get("SFM_DATA_DIR")  # local alternative to DATA_URL
def _model_dir() -> Path:
    """Model files: SFM_MODEL_DIR, or models/ next to the source tree, the working directory or /app."""
    if os.environ.get("SFM_MODEL_DIR"):
        return Path(os.environ["SFM_MODEL_DIR"])
    for base in (Path(__file__).resolve().parents[3], Path.cwd(), Path("/app")):
        if (base / "models").is_dir():
            return base / "models"
    return Path("models")


MODEL_DIR = _model_dir()
ALLOWED_ORIGIN = os.environ.get("SFM_ALLOWED_ORIGIN", "https://eigenreza.github.io")
SERVING_URL = os.environ.get("SFM_SERVING_URL")  # Databricks endpoint invocations URL
SERVING_TOKEN_ENV = "SFM_SERVING_TOKEN"
CACHE_S = 300

app = FastAPI(
    title="shopfloor-mlops API",
    version=VERSION,
    description="Machine status, scores, explanations, inspection, agents and catalogue search "
                "for a compressed-air unit and a product line (replayed open data).",
)
app.add_middleware(CORSMiddleware, allow_origins=[ALLOWED_ORIGIN, "http://localhost:4173",
                                                  "http://localhost:5173"],
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type"])

limits = {
    "assistant": RateLimiter(per_visitor=10, window_s=3600, daily_cap=60),
    "audit": RateLimiter(per_visitor=3, window_s=3600, daily_cap=20),
    "inspect": RateLimiter(per_visitor=30, window_s=3600, daily_cap=1000),
    "score": RateLimiter(per_visitor=60, window_s=3600, daily_cap=2000),
}


def limited(kind: str):
    def dep(request: Request):
        ok, why = limits[kind].check(visitor_key(request.client.host if request.client else None))
        if not ok:
            raise HTTPException(429, why)
    return dep


_cache: dict[str, tuple[float, object]] = {}


def published(name: str):
    """Read a published data file (cached for five minutes)."""
    hit = _cache.get(name)
    if hit and time.time() - hit[0] < CACHE_S:
        return hit[1]
    if DATA_DIR:
        p = Path(DATA_DIR) / name
        if not p.exists():
            raise HTTPException(404, f"{name} not published")
        val = json.loads(p.read_text(encoding="utf-8"))
    else:
        r = httpx.get(DATA_URL + name, timeout=10)
        if r.status_code != 200:
            raise HTTPException(502, f"{name} not available")
        val = r.json()
    _cache[name] = (time.time(), val)
    return val


@app.get("/health")
def health():
    return {"status": "ok", "version": VERSION,
            "inspection_model": (MODEL_DIR / "detector.onnx").exists(),
            "fallback_scorer": (MODEL_DIR / "rules.onnx").exists()}


@app.get("/status")
def status():
    """Machine status as last published by the pipeline."""
    return published("overview/status.json")


@app.get("/scores")
def scores():
    """Health score of the last 7 days (10-minute maxima) with the threshold."""
    return published("overview/health_7d.json")


class ScoreRequest(BaseModel):
    features: dict[str, float] = Field(description="Window features of one minute, as in gold_features: the "
                                       "registered model's input. The fallback copy uses only the signal "
                                       "means and the loaded share over 60 minutes.")


@lru_cache(maxsize=1)
def _fallback():
    import onnxruntime as ort

    sess = ort.InferenceSession(str(MODEL_DIR / "rules.onnx"), providers=["CPUExecutionProvider"])
    inputs = sess.get_modelmeta().custom_metadata_map["inputs"].split(",")
    return sess, inputs


def score_features(features: dict[str, float]) -> dict:
    """Score on the serving endpoint; fall back to the ONNX copy and say so."""
    if SERVING_URL and os.environ.get(SERVING_TOKEN_ENV):
        try:
            r = httpx.post(SERVING_URL, timeout=8,
                           headers={"Authorization": f"Bearer {os.environ[SERVING_TOKEN_ENV]}"},
                           json={"dataframe_records": [features]})
            if r.status_code == 200:
                pred = r.json()["predictions"][0]
                return {"score": float(pred if not isinstance(pred, dict) else pred["score"]),
                        "source": "serving endpoint"}
            if r.status_code in (400, 422):  # the input is wrong, not the endpoint: say so, do not hide it
                raise HTTPException(422, "the serving model rejected the input; send the window features of "
                                         "one minute as listed in the model's signature")
        except httpx.HTTPError:
            pass
    sess, inputs = _fallback()
    missing = [c for c in inputs if c not in features]
    if missing:
        raise HTTPException(422, f"missing features: {', '.join(missing)}")
    x = np.array([[features[c] for c in inputs]], dtype=np.float32)
    score, contrib = sess.run(None, {"x": x})
    top = sorted(zip(inputs, contrib[0].tolist()), key=lambda t: -t[1])[:3]
    return {"score": float(score[0]), "source": "fallback copy in this service (endpoint unavailable)",
            "top_signals": [{"signal": s, "contribution": round(v, 4)} for s, v in top if v > 0]}


@app.post("/score", dependencies=[Depends(limited("score"))])
def score_now(req: ScoreRequest):
    return score_features(req.features)


@lru_cache(maxsize=1)
def _inspector():
    from sfm.api.inspection import Inspector

    return Inspector(MODEL_DIR)


@app.post("/inspect", dependencies=[Depends(limited("inspect"))])
async def inspect(product: str = Form(...), setting: str = Form("balanced"),
                  image: UploadFile = File(...)):
    data = await image.read(2 * 1024 * 1024 + 1)
    try:
        return _inspector().score(product, data, setting)
    except KeyError:
        raise HTTPException(404, "unknown product") from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    except Exception:
        raise HTTPException(422, "the file could not be read as an image") from None


@app.get("/catalog/search")
def catalog_search(q: str):
    """Search table and column descriptions of the data catalogue."""
    cat = published("catalog/index.json")
    words = [w for w in q.lower().split() if w]
    hits = []
    for item in cat.get("items", []):
        text = (item["name"] + " " + item.get("description", "")).lower()
        score = sum(text.count(w) for w in words)
        if score:
            hits.append((score, item))
    return {"query": q, "results": [h for _, h in sorted(hits, key=lambda t: -t[0])[:10]]}


# ---------------- agents ----------------

class Question(BaseModel):
    question: str = Field(max_length=2000)


class Decision(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")


_decisions = {"approved": 0, "rejected": 0}
_model_calls: list[float] = []
MODEL_CALLS_PER_MINUTE = 12


def _model_slot() -> bool:
    """Global limiter: at most MODEL_CALLS_PER_MINUTE questions or audits start per minute."""
    now = time.time()
    while _model_calls and now - _model_calls[0] > 60:
        _model_calls.pop(0)
    if len(_model_calls) >= MODEL_CALLS_PER_MINUTE:
        return False
    _model_calls.append(now)
    return True


@lru_cache(maxsize=1)
def _llm():
    from sfm.agents.assistant import groq_model

    return groq_model()


@app.post("/assistant", dependencies=[Depends(limited("assistant"))])
async def assistant(q: Question):
    """Ask the maintenance assistant. The question is not stored."""
    from sfm.agents.assistant import UNAVAILABLE, ask

    if not _model_slot():
        raise HTTPException(429, "the assistant is busy; please try again in a minute")
    try:
        ans = await ask(q.question, _llm())
    except Exception:
        return {"answer": UNAVAILABLE, "label": None, "tool_calls": [], "work_order": None,
                "refused": False, "error": "unavailable"}
    d = ans.to_dict()
    _usage_log(d)
    return {k: d[k] for k in ("answer", "label", "tool_calls", "work_order", "refused", "error")}


def _usage_log(d: dict) -> None:
    """Monitoring without user text: tool names, tokens, latency, errors."""
    line = {"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "tools": [c["tool"] for c in d["tool_calls"]],
            "tokens": d.get("tokens", {}), "latency_s": d.get("latency_s"), "error": d.get("error"),
            "refused": d.get("refused"), "label": bool(d.get("label"))}
    path = Path(os.environ.get("SFM_USAGE_LOG", "/tmp/sfm_agent_usage.jsonl"))
    try:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")
    except OSError:
        pass


@app.post("/assistant/decision")
def assistant_decision(d: Decision):
    """Counts approvals and rejections of work-order drafts anonymously."""
    _decisions[d.decision] += 1
    return {"counted": True}


@app.get("/assistant/decisions")
def assistant_decisions():
    return dict(_decisions)


_audit_cache: dict = {}


@app.post("/audit/sample", dependencies=[Depends(limited("audit"))])
def audit_sample():
    """Audit of the sample plant from cached checker evidence: one model call per request,
    reused for ten minutes."""
    from sfm.audit import agent

    hit = _audit_cache.get("r")
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    if not _model_slot():
        raise HTTPException(429, "the audit service is busy; please try again in a minute")
    root = repo_root() / "examples" / "sample-plant"
    try:
        model = _llm()
        model.max_tokens = 4000  # the report needs more room than a chat answer
        model.reasoning_effort = "low"
        model.request_timeout = 60
        r = agent.run(root, "sample-plant-live", model, save=False)
    except Exception:
        raise HTTPException(503, "the audit service is unavailable right now") from None
    if r["findings"]:
        _audit_cache["r"] = (time.time(), r)
    return r
