"""API: health, published data, on-demand scoring with fallback, inspection, limits, CORS."""

import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def client(tmp_path, monkeypatch):
    from sfm.ml.approaches import RulesModel
    from sfm.ml.onnx_rules import INPUTS, build

    models = tmp_path / "models"
    models.mkdir()
    rng = np.random.default_rng(0)
    df = pd.DataFrame(rng.normal(size=(500, len(INPUTS))), columns=INPUTS)
    (models / "rules.onnx").write_bytes(build(RulesModel().fit(df)).SerializeToString())
    data = tmp_path / "data"
    (data / "overview").mkdir(parents=True)
    (data / "overview" / "status.json").write_text(json.dumps({"state": "normal"}))
    (data / "catalog").mkdir()
    (data / "catalog" / "index.json").write_text(json.dumps({"items": [
        {"name": "silver_telemetry", "description": "checked one-minute telemetry"},
        {"name": "gold_features", "description": "window features for the models"}]}))

    import sfm.api.main as m

    monkeypatch.setattr(m, "MODEL_DIR", models)
    monkeypatch.setattr(m, "DATA_DIR", str(data))
    monkeypatch.setattr(m, "SERVING_URL", None)
    m._fallback.cache_clear()
    m._cache.clear()
    for lim in m.limits.values():
        lim.hits.clear()
        lim.day_count = 0
    return TestClient(m.app), INPUTS


def test_health(client):
    c, _ = client
    r = c.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert r.json()["fallback_scorer"] is True


def test_status_from_published_data(client):
    c, _ = client
    assert c.get("/status").json() == {"state": "normal"}


def test_score_falls_back_to_onnx_and_says_so(client):
    c, inputs = client
    r = c.post("/score", json={"features": {k: 50.0 for k in inputs}})
    body = r.json()
    assert r.status_code == 200
    assert body["score"] > 0
    assert "fallback" in body["source"]
    assert body["top_signals"]


def test_score_with_missing_features_is_rejected(client):
    c, inputs = client
    r = c.post("/score", json={"features": {inputs[0]: 1.0}})
    assert r.status_code == 422


def test_rate_limit_per_visitor(client):
    c, inputs = client
    import sfm.api.main as m

    m.limits["score"].per_visitor = 3
    codes = [c.post("/score", json={"features": {k: 0.0 for k in inputs}}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    m.limits["score"].per_visitor = 60


def test_catalog_search(client):
    c, _ = client
    r = c.get("/catalog/search", params={"q": "features"})
    assert [x["name"] for x in r.json()["results"]] == ["gold_features"]


def test_cors_allows_only_the_site_origin(client):
    c, _ = client
    ok = c.options("/health", headers={"Origin": "https://eigenreza.github.io",
                                        "Access-Control-Request-Method": "GET"})
    bad = c.options("/health", headers={"Origin": "https://example.com",
                                         "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "https://eigenreza.github.io"
    assert "access-control-allow-origin" not in bad.headers


@pytest.mark.skipif(not (ROOT / "models" / "detector.onnx").exists(), reason="models not packaged")
def test_inspect_real_image_and_reject_non_images(monkeypatch):
    from PIL import Image

    import sfm.api.main as m

    monkeypatch.setattr(m, "MODEL_DIR", ROOT / "models")
    m._inspector.cache_clear()
    c = TestClient(m.app)
    buf = io.BytesIO()
    Image.new("RGB", (300, 200), (120, 120, 120)).save(buf, format="JPEG")
    r = c.post("/inspect", data={"product": "pcb1", "setting": "balanced"},
               files={"image": ("x.jpg", buf.getvalue(), "image/jpeg")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["verdict"] in {"good", "check", "defect"}
    assert body["heatmap_png"].startswith("data:image/png;base64,")
    r = c.post("/inspect", data={"product": "pcb1"},
               files={"image": ("x.jpg", b"not an image", "image/jpeg")})
    assert r.status_code == 422
    r = c.post("/inspect", data={"product": "cashew", "setting": "fewer_false_rejects"},
               files={"image": ("x.jpg", buf.getvalue(), "image/jpeg")})
    assert r.status_code == 422 and "calibration" in r.json()["detail"]


def _endpoint(monkeypatch, status, body=None, error=None):
    import httpx

    import sfm.api.main as m

    def post(url, **kw):
        if error:
            raise error
        return httpx.Response(status, json=body or {}, request=httpx.Request("POST", url))

    monkeypatch.setattr(m, "SERVING_URL", "http://endpoint.invalid/invocations")
    monkeypatch.setenv(m.SERVING_TOKEN_ENV, "t")
    monkeypatch.setattr(m.httpx, "post", post)


def test_score_uses_the_endpoint_when_it_answers(client, monkeypatch):
    c, inputs = client
    _endpoint(monkeypatch, 200, {"predictions": [{"score": 1.5}]})
    body = c.post("/score", json={"features": {k: 0.0 for k in inputs}}).json()
    assert body == {"score": 1.5, "source": "serving endpoint"}


def test_score_falls_back_when_the_endpoint_is_down(client, monkeypatch):
    import httpx

    c, inputs = client
    _endpoint(monkeypatch, 0, error=httpx.ConnectError("refused"))
    body = c.post("/score", json={"features": {k: 50.0 for k in inputs}}).json()
    assert "fallback" in body["source"]


def test_score_reports_input_the_endpoint_rejects(client, monkeypatch):
    c, inputs = client
    _endpoint(monkeypatch, 400, {"error_code": "INVALID_PARAMETER_VALUE"})
    r = c.post("/score", json={"features": {k: 50.0 for k in inputs}})
    assert r.status_code == 422 and "signature" in r.json()["detail"]
