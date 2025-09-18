"""Energy extension: electricity prices, a load forecast and the production plan per day.

- Prices: Norwegian day-ahead prices for price area NO1 (Oslo) from hvakosterstrommen.no,
  which republishes ENTSO-E prices in NOK per kWh without VAT. Cached locally.
- Load: a steel plant's 15-minute electricity use (UCI, South Korea, 2018), replayed on today's
  calendar with weekdays aligned, as an example load profile from another country.
- Forecast: next-day load per 15 minutes with a 10% to 90% band (LightGBM quantile models),
  trained on January to September 2018, checked on October to December.
- Plan: six flexible two-hour batches a day, usually run when the plant's load is highest, moved
  within a window (Low 1 h, Medium 3 h, High 6 h either way) to cheaper hours (sfm.energy.schedule).

Run: python -m sfm.energy.build --days 14
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from sfm.energy.schedule import Batch, plan, schedule_cost

ROOT = Path(__file__).resolve().parents[3]
STEEL = ROOT / "data" / "raw" / "steel" / "extracted" / "Steel_industry_data.csv"
CACHE = ROOT / "data" / "cache" / "prices"
RESULTS = ROOT / "results" / "energy"
AREA = "NO1"
FLEX = {"low": 4, "medium": 12, "high": 24}  # window either way, in 15-minute slots
N_BATCHES, BATCH_SLOTS, FLEX_SHARE = 6, 8, 0.30
SEED = 42
ATTRIBUTION = "Strømpriser levert av Hva koster strømmen.no"


def prices(day: date, area: str = AREA) -> np.ndarray | None:
    """96 quarter-hour prices (NOK per kWh, without VAT) for a day in Norwegian local time."""
    p = CACHE / area / f"{day.isoformat()}.json"
    if not p.exists():
        url = f"https://www.hvakosterstrommen.no/api/v1/prices/{day.year}/{day:%m-%d}_{area}.json"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "sfm-client"}), timeout=20) as r:
                data = r.read()
        except Exception:
            return None
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    rows = json.loads(p.read_text(encoding="utf-8"))
    out = np.full(96, np.nan)
    for r in rows:
        t0 = pd.Timestamp(r["time_start"]).tz_convert("Europe/Oslo")
        t1 = pd.Timestamp(r["time_end"]).tz_convert("Europe/Oslo")
        a = t0.hour * 4 + t0.minute // 15
        b = 96 if t1.date() > t0.date() else t1.hour * 4 + t1.minute // 15
        out[a:max(b, a + 1)] = r["NOK_per_kWh"]
    if np.isnan(out).all():
        return None
    return pd.Series(out).ffill().bfill().to_numpy()


def load_steel() -> pd.Series:
    df = pd.read_csv(STEEL)
    t = pd.to_datetime(df["date"], format="%d/%m/%Y %H:%M") - pd.Timedelta(minutes=15)  # interval start
    return pd.Series(df["Usage_kWh"].to_numpy(), index=t).sort_index()


def steel_day(d: date) -> date:
    """Maps a calendar day onto 2018 with the same weekday (2018-01-01 was a Monday)."""
    anchor = date(2018, 1, 1)
    offset = (d - date(2024, 1, 1)).days % 364  # 2024-01-01 was a Monday; 364 days keep weekdays
    return anchor + timedelta(days=offset)


def _features(s: pd.Series) -> pd.DataFrame:
    f = pd.DataFrame({"y": s})
    f["slot"] = s.index.hour * 4 + s.index.minute // 15
    f["weekday"] = s.index.weekday
    f["lag_day"] = s.shift(96)
    f["lag_week"] = s.shift(96 * 7)
    f["prev_day_mean"] = s.rolling(96).mean().shift(96 - 0).reindex(s.index)
    return f.dropna()


def train_forecast(s: pd.Series):
    import lightgbm as lgb

    f = _features(s)
    train = f[f.index < "2018-10-01"]
    test = f[f.index >= "2018-10-01"]
    cols = ["slot", "weekday", "lag_day", "lag_week", "prev_day_mean"]
    models = {}
    for q in (0.1, 0.5, 0.9):
        m = lgb.LGBMRegressor(objective="quantile", alpha=q, n_estimators=300, learning_rate=0.05,
                              num_leaves=31, min_child_samples=50, random_state=SEED, verbose=-1)
        m.fit(train[cols], train["y"])
        models[q] = m
    pred = {q: m.predict(test[cols]) for q, m in models.items()}
    mae = float(np.mean(np.abs(pred[0.5] - test["y"])))
    naive = float(np.mean(np.abs(test["lag_week"] - test["y"])))
    cover = float(np.mean((test["y"] >= pred[0.1]) & (test["y"] <= pred[0.9])))
    evaluation = {"test_period": "2018-10-01 to 2018-12-31", "slots": len(test), "mae_kwh_per_15min": mae,
                  "mae_same_slot_last_week": naive, "band_10_90_coverage": cover}
    return models, cols, f, evaluation


def day_plan(day: date, models, cols, feats: pd.DataFrame, cap: float) -> dict | None:
    pr = prices(day)
    if pr is None:
        return None
    sd = steel_day(day)
    rows = feats[(feats.index >= pd.Timestamp(sd)) & (feats.index < pd.Timestamp(sd) + pd.Timedelta(days=1))]
    if len(rows) != 96:
        return None
    q = {k: np.clip(m.predict(rows[cols]), 0, None) for k, m in models.items()}
    total = q[0.5].sum()
    kwh_per_slot = FLEX_SHARE * total / (N_BATCHES * BATCH_SLOTS)
    base = q[0.5] * (1 - FLEX_SHARE)
    # usual schedule: the plant runs its heavy batches when its load is highest
    order = np.argsort(-np.convolve(q[0.5], np.ones(BATCH_SLOTS), "valid"))
    usual, taken = [], np.zeros(96, bool)
    for s in order:
        if len(usual) == N_BATCHES:
            break
        if not taken[s:s + BATCH_SLOTS].any():
            usual.append(int(s))
            taken[s:s + BATCH_SLOTS] = True
    usual.sort()
    out = {"date": day.isoformat(), "dataset_date": sd.isoformat(), "prices": [round(float(x), 4) for x in pr],
           "forecast": {"p10": [round(float(x), 1) for x in q[0.1]], "p50": [round(float(x), 1) for x in q[0.5]],
                        "p90": [round(float(x), 1) for x in q[0.9]]},
           "batch": {"count": N_BATCHES, "hours": BATCH_SLOTS / 4, "kwh_per_15min": round(kwh_per_slot, 1)},
           "usual": usual, "plans": {}}
    for name, w in FLEX.items():
        batches = [Batch(f"b{i + 1}", u, BATCH_SLOTS, kwh_per_slot, max(0, u - w), min(96 - BATCH_SLOTS, u + w))
                   for i, u in enumerate(usual)]
        usual_cost = schedule_cost(pr, batches, {b.id: b.usual_start for b in batches})
        r = plan(pr, batches, base, cap, max_parallel=2)
        out["plans"][name] = {"starts": [r.starts[b.id] for b in batches], "status": r.status,
                              "usual_cost_nok": round(usual_cost, 2), "planned_cost_nok": round(r.cost, 2),
                              "saving_nok": round(usual_cost - r.cost, 2),
                              "saving_share": round((usual_cost - r.cost) / usual_cost, 4) if usual_cost else None}
    return out


def build(days: int, today: date | None = None) -> dict:
    today = today or pd.Timestamp.now(tz="Europe/Oslo").date()
    s = load_steel()
    models, cols, feats, evaluation = train_forecast(s)
    cap = float(s.max())
    out = []
    for k in range(days - 1, -2, -1):  # past days, today and tomorrow if published
        d = today - timedelta(days=k)
        p = day_plan(d, models, cols, feats, cap)
        if p:
            out.append(p)
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "forecast_evaluation.json").write_text(json.dumps(evaluation, indent=1) + "\n")
    return {"days": out, "forecast_evaluation": evaluation, "power_cap_kwh_per_15min": cap,
            "area": AREA, "attribution": ATTRIBUTION}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--days", type=int, default=14)
    a = p.parse_args()
    r = build(a.days)
    print(json.dumps(r["forecast_evaluation"], indent=1))
    for d in r["days"]:
        print(d["date"], {k: (v["saving_nok"], v["saving_share"]) for k, v in d["plans"].items()})


if __name__ == "__main__":
    main()
