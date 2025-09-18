import { useEffect, useRef, useState } from "react";
import { Details, Gate, Guide, Intro, Segmented, fmtNum, useData, useParam } from "../lib";

const FLEX = ["low", "medium", "high"] as const;
type Flex = (typeof FLEX)[number];
const FLEX_LABEL: Record<Flex, string> = { low: "Low", medium: "Medium", high: "High" };
const FLEX_HOURS: Record<Flex, number> = { low: 1, medium: 3, high: 6 };

type Index = { dates: string[]; area: string; attribution: string;
  forecast_evaluation: { mae_kwh_per_15min: number; mae_same_slot_last_week: number; band_10_90_coverage: number; slots: number } };
type Day = { date: string; dataset_date: string; prices: number[];
  forecast: { p10: number[]; p50: number[]; p90: number[] };
  batch: { count: number; hours: number; kwh_per_15min: number }; usual: number[];
  plans: Record<Flex, { starts: number[]; status: string; usual_cost_nok: number; planned_cost_nok: number; saving_nok: number; saving_share: number | null }> };

function dayLabel(d: string) {
  return new Date(d + "T12:00:00Z").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}
function hhmm(slot: number) {
  return `${String(Math.floor(slot / 4)).padStart(2, "0")}:${String((slot % 4) * 15).padStart(2, "0")}`;
}

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(900);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver((e) => setW(Math.max(300, Math.round(e[0].contentRect.width))));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

function PlanChart({ d, flex }: { d: Day; flex: Flex }) {
  const [ref, W] = useWidth();
  const H = W < 600 ? 220 : 260, P = { l: 48, r: 12, t: 16, b: 58 };
  const max = Math.max(...d.prices) * 1.1;
  const x = (slot: number) => P.l + (slot / 96) * (W - P.l - P.r);
  const y = (v: number) => H - P.b - (v / max) * (H - P.t - P.b);
  const line = d.prices.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p).toFixed(1)}`).join("");
  const plan = d.plans[flex];
  const rowY = { usual: H - P.b + 10, planned: H - P.b + 30 };
  const bw = (x(d.batch.hours * 4) - x(0));
  return (
    <div ref={ref} className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} role="img"
        aria-label={`Electricity price per 15 minutes on ${dayLabel(d.date)}. Usual batch starts ${d.usual.map(hhmm).join(", ")}; planned starts ${plan.starts.map(hhmm).join(", ")}.`}>
        {[0, max / 2].map((v) => (
          <g key={v}><line x1={P.l} x2={W - P.r} y1={y(v)} y2={y(v)} stroke="#E7E5E4" />
            <text x={P.l - 6} y={y(v) + 4} textAnchor="end" fontSize="12" fill="#57534E">{v.toFixed(2)}</text></g>))}
        <path d={line} fill="none" stroke="#57534E" strokeWidth="1.5" />
        <text x={P.l + 4} y={P.t + 2} fontSize="12" fill="#57534E">Price (NOK per kWh)</text>
        <text x={P.l - 6} y={rowY.usual + 11} textAnchor="end" fontSize="12" fill="#1C1C1A">Usual</text>
        <text x={P.l - 6} y={rowY.planned + 11} textAnchor="end" fontSize="12" fill="#1C1C1A">Plan</text>
        {d.usual.map((s, i) => <rect key={`u${i}`} x={x(s)} y={rowY.usual} width={bw} height={14} fill="none" stroke="#1C1C1A" />)}
        {plan.starts.map((s, i) => <rect key={`p${i}`} x={x(s)} y={rowY.planned} width={bw} height={14} fill="#1D4E89" />)}
        {[0, 6, 12, 18, 24].map((h) => (
          <text key={h} x={x(h * 4)} y={H - 4} fontSize="12" fill="#57534E" textAnchor={h === 0 ? "start" : h === 24 ? "end" : "middle"}>{`${String(h).padStart(2, "0")}:00`}</text>))}
      </svg>
    </div>
  );
}

function ForecastChart({ d }: { d: Day }) {
  const [ref, W] = useWidth();
  const H = 180, P = { l: 48, r: 12, t: 12, b: 22 };
  const max = Math.max(...d.forecast.p90) * 1.1 || 1;
  const x = (i: number) => P.l + (i / 95) * (W - P.l - P.r);
  const y = (v: number) => H - P.b - (v / max) * (H - P.t - P.b);
  const band = d.forecast.p90.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join("") +
    [...d.forecast.p10].reverse().map((v, i) => `L${x(95 - i)},${y(v)}`).join("") + "Z";
  const mid = d.forecast.p50.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join("");
  return (
    <div ref={ref} className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} role="img" aria-label="Forecast of the plant's electricity use per 15 minutes with a band from the 10th to the 90th percentile.">
        <path d={band} fill="#1D4E89" opacity="0.15" />
        <path d={mid} fill="none" stroke="#1D4E89" strokeWidth="1.5" />
        <text x={P.l - 6} y={y(max * 0.9) + 4} textAnchor="end" fontSize="12" fill="#57534E">{(max * 0.9).toFixed(0)}</text>
        <text x={P.l - 6} y={y(0) + 4} textAnchor="end" fontSize="12" fill="#57534E">0</text>
        <text x={P.l + 4} y={P.t + 2} fontSize="12" fill="#57534E">Forecast use (kWh per 15 minutes)</text>
      </svg>
    </div>
  );
}

export function Energy() {
  const idx = useData<Index>("energy/index.json");
  return <Gate d={idx}>{(ix) => <EnergyBody ix={ix} />}</Gate>;
}

function EnergyBody({ ix }: { ix: Index }) {
  const dates = ix.dates;
  const [date, setDate] = useParam<string>("day", dates[dates.length - 1], dates);
  const [flex, setFlex] = useParam<Flex>("flex", "medium", FLEX);
  const d = useData<Day>(`energy/${date}.json`);
  const i = dates.indexOf(date);
  const step = (k: number) => { const j = i + k; if (j >= 0 && j < dates.length) setDate(dates[j]); };
  return (
    <>
      <Intro what="Electricity prices change every hour. This plan moves the plant's energy-heavy batches to cheaper hours, within the plant's limits, to cut the power bill. The prices are the real prices for Oslo on each day; the plant's power use is a recorded profile from a steel plant."
        how="Pick a day with the arrows and how flexible production is." />
      <Guide items={[
        <><strong>The sentence below the buttons</strong> tells you how much cheaper the plan is than the usual schedule, in percent and in Norwegian kroner (NOK).</>,
        <><strong>The line</strong> in the chart is the electricity price through the day. <strong>Outlined blocks</strong> show when the batches usually run; <strong>filled blocks</strong> show when the plan runs them. The plan moves blocks under the low parts of the line.</>,
        <><strong>Flexibility</strong> is how far each batch may move: Low up to 1 hour, Medium up to 3 hours, High up to 6 hours. More flexibility gives more savings.</>,
      ]} />
      <div className="controls">
        <div className="stepper" role="group" aria-label="Day" onKeyDown={(e) => {
          if (e.key === "ArrowLeft") { e.preventDefault(); step(-1); }
          if (e.key === "ArrowRight") { e.preventDefault(); step(1); } }}>
          <button type="button" onClick={() => step(-1)} disabled={i <= 0} aria-label="Previous day">‹</button>
          <span aria-live="polite">{dayLabel(date)}</span>
          <button type="button" onClick={() => step(1)} disabled={i >= dates.length - 1} aria-label="Next day">›</button>
        </div>
        <Segmented label="Flexibility" value={flex} onChange={setFlex} options={FLEX.map((f) => ({ value: f, label: FLEX_LABEL[f] }))} />
      </div>
      <Gate d={d}>{(day) => {
        const p = day.plans[flex];
        return (
          <>
            <p className="lead">With {FLEX_LABEL[flex].toLowerCase()} flexibility, the plan for {dayLabel(day.date)} costs an estimated {fmtNum((p.saving_share ?? 0) * 100, 0)}% less than the usual schedule ({fmtNum(p.saving_nok, 0)} NOK).</p>
            <PlanChart d={day} flex={flex} />
            <p className="small muted">Outlined blocks: the usual schedule. Filled blocks: the plan. Line: the electricity price.</p>
            <Details summary="Details: forecast, model and data">
              <h3>Forecast</h3>
              <ForecastChart d={day} />
              <p>The plant's use is forecast per 15 minutes from the same time a day and a week earlier, the time of day and the weekday (gradient boosting with quantile models). The shaded band runs from the 10th to the 90th percentile. On October to December 2018 the forecast was off by {fmtNum(ix.forecast_evaluation.mae_kwh_per_15min, 1)} kWh per 15 minutes on average, against {fmtNum(ix.forecast_evaluation.mae_same_slot_last_week, 1)} for repeating last week, and the band held {fmtNum(ix.forecast_evaluation.band_10_90_coverage * 100, 0)}% of the actual values (an 80% band would hold 80%).</p>
              <h3>The plan</h3>
              <p>{day.batch.count} flexible batches of {day.batch.hours} hours each, using {fmtNum(day.batch.kwh_per_15min, 1)} kWh per 15 minutes, usually run when the plant's load is highest. Each may start up to {FLEX_HOURS[flex]} hours earlier or later, at most two run at the same time, and the plant's total use stays under its highest recorded 15-minute use. A mixed-integer program solved with HiGHS picks the start times with the lowest electricity cost. Status: {p.status}. Usual cost {fmtNum(p.usual_cost_nok, 0)} NOK, planned {fmtNum(p.planned_cost_nok, 0)} NOK.</p>
              <h3>Data</h3>
              <p>Prices: day-ahead prices for price area {ix.area} (Oslo), without VAT, from ENTSO-E through <a href="https://www.hvakosterstrommen.no">{ix.attribution}</a>. Load: an example load profile from a steel plant in South Korea (UCI Steel Industry Energy Consumption, 2018, CC BY 4.0), replayed with weekdays aligned; dataset date {day.dataset_date}. The plant's load comes from another country than the prices.</p>
            </Details>
          </>
        );
      }}</Gate>
    </>
  );
}
