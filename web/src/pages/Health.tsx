import { useState } from "react";
import { ScoreChart, SmallMultiple } from "../charts";
import { Gate, Guide, Intro, Segmented, fmtDatasetDate, fmtDateTime, fmtDuration, fmtNum, setParams, useData, useParam } from "../lib";

const PERIODS = ["7d", "30d", "test2020", "test2022"] as const;
const APPROACHES = ["rules", "anomaly", "early"] as const;
type Period = (typeof PERIODS)[number];
type Approach = (typeof APPROACHES)[number];
const PERIOD_LABEL: Record<Period, string> = { "7d": "7 days", "30d": "30 days", test2020: "Test 2020", test2022: "Test 2022" };
const APPROACH_LABEL: Record<Approach, string> = { rules: "Rules", anomaly: "Anomaly model", early: "Early warning" };
export const APPROACH_COLOR: Record<Approach, string> = { rules: "#D55E00", anomaly: "#0072B2", early: "#009E73" };

type Alarm = { id: string; start: string; end: string; dataset_start: string; duration_minutes: number; peak: number; top_signals: string[]; related_failure: string | null };
type Failure = { id: string; label: string; start: string; end: string; dataset_start: string; first_alarm: string | null; lead_time_hours: number | null; trained_on?: boolean };

// One label per breakdown: its type and how the selected method did on it.
function failureLabel(f: Failure): string {
  const base = f.label.replace(", reported", "");
  if (f.trained_on) return `${base} · used to train this method`;
  if (f.lead_time_hours === null) return `${base} · no warning`;
  return f.lead_time_hours > 0 ? `${base} · warned ${fmtNum(f.lead_time_hours, 1)} h ahead`
    : `${base} · alarm ${fmtNum(-f.lead_time_hours, 1)} h after start`;
}
type View = { period: Period; clock: "replay" | "dataset"; start: string; end: string; dataset_start: string; dataset_end: string;
  threshold: number; points: { t: string; s: number }[]; alarms: Alarm[]; failures: Failure[] };
type Row = { warned: number; of: number; trained_on?: number; median_lead_hours: number | null; false_alarms_per_week: number | null;
  interval: [number | null, number | null] | null; false_alarms: number; counted_weeks: number;
  per_failure?: { id: string; type: string; warned: boolean; lead_time_hours: number | null; first_alarm: string | null }[] };
type Table = { rows: Record<Approach, Row>; note: string };
type Signals = { signals: { key: string; label: string; unit: string; points: { t: string; v: number }[] }[] };
type DetailsData = {
  alarm_rule: { persistence_min: number; quiet_min: number; horizon_h: number; target_false_alarms_per_week: number };
  thresholds: Record<Approach, number>;
  april_check: Record<Approach, { warned: boolean; lead_time_hours: number | null; independent: boolean }>;
  explanations: { set: string; approach: Approach; failure: string; type: string; top_signals: string[]; consistent: boolean }[];
  value: { assumptions: Record<string, number>; approaches: Record<Approach, Record<string, { net_nok_per_year: number | null; counted_weeks: number }>> };
};

function lead(h: number | null): string {
  if (h === null) return "Too few to tell";
  return h >= 0 ? `${fmtNum(h, 1)} h before` : `${fmtNum(-h, 1)} h after start`;
}

function best(rows: Record<Approach, Row>, key: "warned" | "median_lead_hours" | "false_alarms_per_week", low = false): Approach | null {
  const vals = APPROACHES.map((a) => [a, rows[a][key]] as const).filter(([, v]) => v !== null) as [Approach, number][];
  if (vals.length < 2) return null;
  const sorted = [...vals].sort((x, y) => (low ? x[1] - y[1] : y[1] - x[1]));
  return sorted[0][1] === sorted[1][1] ? null : sorted[0][0];
}

export function Health() {
  const [period, setPeriod] = useParam<Period>("period", "test2020", PERIODS);
  const [approach, setApproach] = useParam<Approach>("approach", "rules", APPROACHES);
  const view = useData<View>(`health/${period}_${approach}.json`);
  const table = useData<Table>(`health/${period}_table.json`);
  const [open, setOpen] = useState<Alarm | null>(null);
  const isTest = period.startsWith("test");
  return (
    <>
      <Intro what="Would the system have warned the maintenance team before the compressor broke down? Here you can check it against real breakdowns."
        how="Pick a period and a warning method with the buttons below." />
      <Guide items={[
        <><strong>Period:</strong> "7 days" and "30 days" show the live replay: the recording played back on today's clock, as if it were happening now. "Test 2020" and "Test 2022" show the recording on its original dates, in periods with real, reported breakdowns; the methods never saw these periods while they were built, so they test each method fairly.</>,
        <><strong>Method:</strong> <em>Rules</em> sets a normal range for every sensor and flags readings outside it. <em>Anomaly model</em> learns what normal operation looks like and flags anything different. <em>Early warning</em> learns the pattern seen before a known breakdown. All three run on the same sensor readings.</>,
        <><strong>The chart:</strong> the line is the health score; higher means less normal. When it stays above the dashed <em>Alarm threshold</em> for 10 minutes, an alarm starts (shaded, with a thick mark on the time axis); click an alarm for its details. Hatched areas are real breakdowns; the label above each says how many hours ahead this method warned, or whether it did not.</>,
        <><strong>The table:</strong> a good method warns of many breakdowns, warns early (a long lead time), and raises few false alarms per week. The best value in each column is in bold.</>,
      ]} />
      <div className="controls">
        <Segmented label="Period" value={period} onChange={(v) => { setOpen(null); setPeriod(v); }}
          options={PERIODS.map((p) => ({ value: p, label: PERIOD_LABEL[p] }))} />
        <Segmented label="Approach" value={approach} onChange={(v) => { setOpen(null); setApproach(v); }}
          options={APPROACHES.map((a) => ({ value: a, label: APPROACH_LABEL[a] }))} />
      </div>
      {isTest && <p className="small muted">Thresholds were fixed before these periods were seen.</p>}
      <Gate d={view}>{(v) => v.points.length === 0 ? <p className="muted">No data for this period yet.</p> : (
        <>
          <ScoreChart points={v.points} threshold={v.threshold} color={APPROACH_COLOR[approach]} clock={v.clock}
            start={v.start} end={v.end}
            alarms={v.alarms.map((a) => ({ start: a.start, end: a.end, id: a.id }))}
            failures={v.failures.map((f) => ({ start: f.start, end: f.end, label: failureLabel(f) }))}
            onAlarm={(id) => setOpen(v.alarms.find((a) => a.id === id) ?? null)}
            alt={`${APPROACH_LABEL[approach]} score, ${PERIOD_LABEL[period]}: ${v.alarms.length} alarms, ${v.failures.length} reported failures, threshold ${v.threshold}.`} />
          <p className="small muted">Shaded areas with a thick mark on the time axis are alarms; click one for its details. Hatched areas are reported breakdowns, labelled with how this method did on each.</p>
          {open && (
            <div className="card" role="region" aria-label="Alarm details">
              <p><strong>Alarm</strong> from {v.clock === "replay" ? fmtDateTime(open.start) : fmtDatasetDate(open.dataset_start)}, lasting {fmtDuration(open.duration_minutes)}.</p>
              <p>Main signals: {open.top_signals.length ? open.top_signals.join(", ") : "no single signal stands out"}.</p>
              {v.clock === "replay" && <p className="small muted">Dataset date {fmtDatasetDate(open.dataset_start)}.</p>}
              <button type="button" className="link" onClick={() => setParams({ tab: "assistant", q: `Which signals drove the alarm that started ${open.dataset_start}?` })}>
                Ask the assistant about this alarm</button>{" "}
              <button type="button" className="link" onClick={() => setOpen(null)}>Close</button>
            </div>
          )}
        </>
      )}</Gate>
      <Gate d={table}>{(t) => {
        const bw = best(t.rows, "warned"), bl = best(t.rows, "median_lead_hours"), bf = best(t.rows, "false_alarms_per_week", true);
        return (
          <table className="compare">
            <caption className="sr-only">Comparison of the three approaches for {PERIOD_LABEL[period]}</caption>
            <thead><tr><th scope="col">Approach</th><th scope="col">Failures warned</th><th scope="col">Median lead time</th><th scope="col">False alarms per week</th></tr></thead>
            <tbody>
              {APPROACHES.map((a) => {
                const r = t.rows[a];
                return (
                  <tr key={a} className={a === approach ? "selected" : undefined}>
                    <th scope="row"><span className="swatch" style={{ background: APPROACH_COLOR[a] }} aria-hidden="true" />{APPROACH_LABEL[a]}</th>
                    <td className={a === bw ? "best" : undefined}>{r.of ? `${r.warned} of ${r.of}` : r.trained_on ? "Breakdown here used to train it" : "No failures reported"}</td>
                    <td className={a === bl ? "best" : undefined}>{r.median_lead_hours === null ? "Too few to tell" : lead(r.median_lead_hours)}</td>
                    <td className={a === bf ? "best" : undefined}>{r.false_alarms_per_week === null ? `Too few to tell (${r.false_alarms} in ${fmtNum(r.counted_weeks, 1)} weeks)` :
                      `${fmtNum(r.false_alarms_per_week, 2)}${r.interval && r.interval[0] !== null ? ` (${fmtNum(r.interval[0], 2)} to ${fmtNum(r.interval[1], 2)})` : ""}`}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        );
      }}</Gate>
      <p className="small muted">Best value per column in bold. The range after false alarms per week is a 95% interval from resampling weeks.</p>
      <HealthDetails period={period} />
    </>
  );
}

function HealthDetails({ period }: { period: Period }) {
  const [opened, setOpened] = useState(false);
  return (
    <details className="details" onToggle={(e) => setOpened((e.target as HTMLDetailsElement).open)}>
      <summary>Details: signals, rules, explanations and value</summary>
      {opened && <HealthDetailsBody period={period} />}
    </details>
  );
}

function HealthDetailsBody({ period }: { period: Period }) {
  const sig = useData<Signals>(`health/${period}_signals.json`);
  const det = useData<DetailsData>("health/details.json");
  const table = useData<Table>(`health/${period}_table.json`);
  const view = useData<View>(`health/${period}_rules.json`);
  return (
    <div className="body">
      <h3>Raw signals</h3>
      <Gate d={sig}>{(s) => <Gate d={view}>{(v) => (
        <div className="multiples">{s.signals.map((x) => (
          <SmallMultiple key={x.key} label={x.label} unit={x.unit} points={x.points} clock={v.clock} start={v.start} end={v.end} />))}</div>
      )}</Gate>}</Gate>
      <Gate d={det}>{(d) => (
        <>
          <h3>How alarms are decided</h3>
          <p>An alarm starts when the score stays above its threshold for {d.alarm_rule.persistence_min} minutes in a row and clears after {d.alarm_rule.quiet_min} minutes below it. A failure counts as warned if an alarm starts up to {d.alarm_rule.horizon_h} hours before it or during it. False alarms are counted only away from failures and repairs.</p>
          <h3>How thresholds were set</h3>
          <p>Each approach was trained on February and March 2020. Its threshold is the lowest value that gave at most {d.alarm_rule.target_false_alarms_per_week} false alarm per week on April 2020, then frozen: Rules {d.thresholds.rules}, Anomaly model {d.thresholds.anomaly}, Early warning {d.thresholds.early}. The 18 April 2020 air leak was used once to check the rule: Rules warned {d.april_check.rules.warned ? "during the failure" : "no"}, Anomaly model {d.april_check.anomaly.warned ? "yes" : "did not warn"}; Early warning was trained on that failure, so its check does not count.</p>
          <Gate d={table}>{(t) => t.rows.rules.per_failure ? (
            <>
              <h3>Failure by failure</h3>
              <table className="compare small"><thead><tr><th scope="col">Failure</th>{(["rules", "anomaly", "early"] as Approach[]).map((a) => <th key={a} scope="col">{APPROACH_LABEL[a]}</th>)}</tr></thead>
                <tbody>{t.rows.rules.per_failure.map((f, i) => (
                  <tr key={f.id}><th scope="row">{f.type.replace("_", " ")} ({f.id})</th>
                    {(["rules", "anomaly", "early"] as Approach[]).map((a) => {
                      const p = t.rows[a].per_failure![i];
                      return <td key={a}>{p.warned ? lead(p.lead_time_hours) : "Not warned"}</td>;
                    })}</tr>))}</tbody></table>
              
            </>
          ) : null}</Gate>
          <h3>What drove the first alarm before each warned failure</h3>
          <ul>{d.explanations.filter((e) => e.set === period).map((e, i) => (
            <li key={i}>{APPROACH_LABEL[e.approach]}, {e.type.replace("_", " ")} {e.failure}: {e.top_signals.join(", ")} ({e.consistent ? "fits the failure type" : "does not fit the failure type"}).</li>))}
            {d.explanations.filter((e) => e.set === period).length === 0 && <li>No warned failures in this period.</li>}</ul>
          <h3>Value estimate</h3>
          <p>Assumptions: an unplanned stop costs {fmtNum(d.value.assumptions.cost_unplanned_stop_nok)} NOK, a false call-out {fmtNum(d.value.assumptions.cost_false_callout_nok)} NOK, and a repair needs {d.value.assumptions.planning_hours_needed} hours of warning to be planned (half the value below that). Net value per year, scaled from the test period:</p>
          <ul>{(["rules", "anomaly", "early"] as Approach[]).map((a) => (
            <li key={a}>{APPROACH_LABEL[a]}: {(["test2020", "test2022"]).map((w) => `${w === "test2020" ? "Test 2020" : "Test 2022"} ${fmtNum(d.value.approaches[a][w]?.net_nok_per_year ?? null)} NOK`).join("; ")}</li>))}</ul>
        </>
      )}</Gate>
    </div>
  );
}
