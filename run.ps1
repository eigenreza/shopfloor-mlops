# Entry points for Windows. Usage: ./run.ps1 setup|test|integration|stack|data|models|demo
param([string]$Task = "help")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py = ".venv\Scripts\python.exe"

switch ($Task) {
  "setup" {
    py -3.11 -m venv .venv
    & $py -m pip install --upgrade pip
    & $py -m pip install -e ".[plant,cloud,ml,api,dev]" -r requirements/ci.txt
    Push-Location web; npm ci; Pop-Location
  }
  "test" { & $py -m pytest tests/unit }
  "integration" {
    docker compose up -d mqtt historian
    $env:SFM_TEST_HISTORIAN_DSN = "postgresql://historian:historian@127.0.0.1:25433/historian"
    & $py -m pytest tests/integration -m integration
  }
  "stack" {
    if (-not $env:SFM_GO_LIVE) { $env:SFM_GO_LIVE = (Get-Date).ToUniversalTime().AddDays(-7).ToString("yyyy-MM-ddT00:00:00Z") }
    & $py -m sfm.ops.cloud ensure-replay
    docker compose up -d --build
  }
  "data" {
    & $py -m sfm.ops.cloud ensure-replay
    bash scripts/download_data.sh
  }
  "models" {
    & $py -m sfm.ml.offline --dataset metropt3 --src "data/raw/metropt3/extracted/MetroPT3(AirCompressor).csv" --out data/work/minutes/metropt3.parquet
    & $py -m sfm.ml.offline --dataset metropt2 --src data/raw/metropt2/MetroPT2.csv --out data/work/minutes/metropt2.parquet
    & $py -m sfm.ml.maintenance_eval features
    & $py -m sfm.ml.maintenance_eval develop
    & $py -m sfm.ml.full_scores
    & $py -m sfm.ml.explain
    & $py -m sfm.inspection.train
    & $py -m sfm.ml.package_models
  }
  "demo" {
    & $py -m sfm.ops.publish_site --out web/public/data
    Push-Location web; npm run build; npx vite preview --port 4173; Pop-Location
  }
  default { Write-Output "usage: ./run.ps1 setup|test|integration|stack|data|models|demo" }
}
