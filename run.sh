#!/usr/bin/env bash
# Entry points for Linux and macOS. Usage: ./run.sh setup|test|integration|stack|data|models|demo
set -euo pipefail
cd "$(dirname "$0")"
PY=.venv/bin/python

case "${1:-help}" in
  setup)
    python3.11 -m venv .venv
    $PY -m pip install --upgrade pip
    $PY -m pip install -e ".[plant,cloud,ml,api,dev]" -r requirements/ci.txt
    (cd web && npm ci)
    ;;
  test)
    $PY -m pytest tests/unit
    ;;
  integration)
    docker compose up -d mqtt historian
    SFM_TEST_HISTORIAN_DSN=postgresql://historian:historian@127.0.0.1:25433/historian $PY -m pytest tests/integration -m integration
    ;;
  stack)
    : "${SFM_GO_LIVE:=$(date -u -d '7 days ago' +%Y-%m-%dT00:00:00Z 2>/dev/null || date -u -v-7d +%Y-%m-%dT00:00:00Z)}"
    export SFM_GO_LIVE
    $PY -m sfm.ops.cloud ensure-replay
    docker compose up -d --build
    ;;
  data)
    $PY -m sfm.ops.cloud ensure-replay
    bash scripts/download_data.sh
    ;;
  models)
    $PY -m sfm.ml.offline --dataset metropt3 --src "data/raw/metropt3/extracted/MetroPT3(AirCompressor).csv" --out data/work/minutes/metropt3.parquet
    $PY -m sfm.ml.offline --dataset metropt2 --src data/raw/metropt2/MetroPT2.csv --out data/work/minutes/metropt2.parquet
    $PY -m sfm.ml.maintenance_eval features
    $PY -m sfm.ml.maintenance_eval develop
    $PY -m sfm.ml.full_scores
    $PY -m sfm.ml.explain
    $PY -m sfm.inspection.train
    $PY -m sfm.ml.package_models
    ;;
  demo)
    $PY -m sfm.ops.publish_site --out web/public/data
    (cd web && npm run build && npx vite preview --port 4173)
    ;;
  *)
    echo "usage: ./run.sh setup|test|integration|stack|data|models|demo"
    ;;
esac
