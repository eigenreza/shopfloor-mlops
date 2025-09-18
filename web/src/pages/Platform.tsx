import { Fragment, useState } from "react";
import { API, Details, Gate, Guide, Intro, Segmented, fmtDateTime, fmtNum, minutesSince, useData, useParam } from "../lib";

const VIEWS = ["pipelines", "quality", "models", "deployments", "audit"] as const;
type ViewKey = (typeof VIEWS)[number];
const LABEL: Record<ViewKey, string> = { pipelines: "Pipelines", quality: "Quality", models: "Models", deployments: "Deployments", audit: "Audit" };
const REPO_BLOB = "https://github.com/eigenreza/shopfloor-mlops/blob/main/";

type Slo = { name: string; target: number; description: string; achieved: number | null; met: boolean | null; budget_left: number | null; budget_spent: boolean | null; good: number; total: number };
type Pipelines = { stages: { from: string; to: string; limit_minutes: number; delay_minutes: number | null }[]; last_run: { start: string; status: string } | null; runs_30d: number };
type Status = { last_data_utc: string | null };

export function Platform() {
  const [view, setView] = useParam<ViewKey>("view", "pipelines", VIEWS);
  return (
    <>
      <Intro what="Behind the scenes: the engineering that keeps the data flowing, checked and trustworthy, and the models safe in production. This page is mainly for engineers; the short version for everyone else: it shows whether data arrives on time, whether it passed its checks, which model versions are in use, and what was released when."
        how="Choose a view with the buttons below." />
      <Guide title="What each view shows" items={[
        <><strong>Pipelines:</strong> the path data takes from the machine to this site, step by step, with how many minutes each step took against its time limit. Below it are the service levels: promises such as "95% of hours with data on time". The <em>budget</em> is how many misses the promise still allows over 30 days.</>,
        <><strong>Quality:</strong> the automatic checks every batch of data passes before it is used, and how often each check failed in the last 7 days. A batch that fails is <em>quarantined</em>: set aside, kept for inspection and never used by the models.</>,
        <><strong>Models:</strong> the model that raises alarms today (the champion), the one tested alongside it in the background (the challenger), and <em>drift</em>: how different the latest sensor readings are from the months the models learned on, which tells the team when retraining is worth checking.</>,
        <><strong>Deployments:</strong> which versions of code, models and prompts run where. <em>dev</em> is the developer's workspace, <em>test</em> is a temporary copy where every change is tested automatically, and <em>prod</em> (production) is what feeds this site. A change reaches prod only after it passes test and a person approves it.</>,
        <><strong>Audit:</strong> an AI review of a plant's infrastructure and data setup. Each finding has a severity, its impact, a fix, and the exact file and line as evidence. Choose <em>Sample plant</em> and <em>Run audit again</em> to watch it run live.</>,
      ]} />
      <div className="controls">
        <Segmented label="View" value={view} onChange={setView} options={VIEWS.map((v) => ({ value: v, label: LABEL[v] }))} />
      </div>
      {view === "pipelines" && <PipelinesView />}
      {view === "quality" && <QualityView />}
      {view === "models" && <ModelsView />}
      {view === "deployments" && <DeploymentsView />}
      {view === "audit" && <AuditView />}
      <PlatformDetails />
    </>
  );
}

function PipelinesView() {
  const p = useData<Pipelines>("platform/pipelines.json");
  const s = useData<Slo[]>("platform/slos.json");
  const st = useData<Status>("overview/status.json");
  return (
    <>
      <Gate d={st}>{(x) => {
        const m = minutesSince(x.last_data_utc);
        if (m === null) return <p>No data yet.</p>;
        const late = m > 90;
        return late ? <p className="late" role="status">Data is late (last received {m < 180 ? `${m} minutes` : `${fmtNum(m / 60, 1)} hours`} ago).</p>
          : <p>All stages fresh. Last data {m} minutes ago.</p>;
      }}</Gate>
      <Gate d={p}>{(x) => (
        <ol className="flow" aria-label="Stages of the data path, left to right">
          {["controller", ...x.stages.map((a) => a.to)].map((name, i) => {
            const st = x.stages[i];
            return (
              <li key={name}><span className="node">{name}</span>
                {st && <span className={`arrow${st.delay_minutes !== null && st.delay_minutes > st.limit_minutes ? " over" : ""}`}>
                  {st.delay_minutes === null ? "no data yet" : `${fmtNum(st.delay_minutes)} min`}<span className="small muted"> (limit {st.limit_minutes})</span></span>}
              </li>);
          })}
        </ol>
      )}</Gate>
      <Gate d={s}>{(slos) => (
        <ul className="slos">{slos.map((o) => (
          <li key={o.name}><strong>{o.name}:</strong> {Math.round(o.target * 100)}% of {o.description}. {o.achieved === null ? "No data yet." :
            o.budget_spent ? `The ${o.name.toLowerCase()} budget for the last 30 days is used up.` :
            `Achieved ${fmtNum(o.achieved * 100, 1)}% (${o.good} of ${o.total}). Budget left: ${fmtNum((o.budget_left ?? 0) * 100)}%.`}</li>))}</ul>
      )}</Gate>
    </>
  );
}

function QualityView() {
  const q = useData<{ checks: { check: string; layer: string; last: string | null; failures_7d: number }[]; quarantined_7d: number }>("platform/quality.json");
  return (
    <Gate d={q}>{(x) => x.checks.length === 0 ? <p>No data for this period yet.</p> : (
      <>
        <table className="compare">
          <thead><tr><th scope="col">Check</th><th scope="col">Layer</th><th scope="col">Last result</th><th scope="col">Failures, last 7 days</th></tr></thead>
          <tbody>{x.checks.map((c) => (<tr key={c.check + c.layer}><th scope="row">{c.check}</th><td>{c.layer}</td><td>{c.last ?? "No data yet"}</td><td>{c.failures_7d}</td></tr>))}</tbody>
        </table>
        <p>Batches quarantined in the last 7 days: {x.quarantined_7d}. <a href={`${import.meta.env.BASE_URL}catalog/`}>Data catalogue</a></p>
      </>
    )}</Gate>
  );
}

type Models = {
  maintenance: { champion: { name: string; version: number; warned: string; false_alarms_per_week: number };
    challenger: { name: string; version: number; warned: string; false_alarms_per_week: number };
    last_decision: string; drift: { feature: string; level: string; psi: number | null }[] };
  inspection: { in_use: { name: string; version: number; image_auroc: Record<string, number> }; challenger: null | object };
};
const PRODUCT_WORDS: Record<string, string> = { pcb1: "circuit board", capsules: "capsules", cashew: "cashew" };
const FEATURE_WORDS: Record<string, string> = { tp3_mean_60: "Panel pressure", res_mean_60: "Reservoir pressure", dvp_mean_60: "Dryer tower pressure drop",
  oil_mean_60: "Oil temperature", cur_mean_60: "Motor current", loaded_share_60: "Time loaded" };

function ModelsView() {
  const m = useData<Models>("platform/models.json");
  return (
    <Gate d={m}>{(x) => (
      <div className="two">
        <section><h3>Machine health</h3>
          <p>In use: {x.maintenance.champion.name} (version {x.maintenance.champion.version}), test 2020: {x.maintenance.champion.warned} failures warned, {x.maintenance.champion.false_alarms_per_week} false alarms per week.</p>
          <p>Tested alongside: {x.maintenance.challenger.name} (version {x.maintenance.challenger.version}), {x.maintenance.challenger.warned} warned, {x.maintenance.challenger.false_alarms_per_week} false alarms per week.</p>
          <p>Last decision: {x.maintenance.last_decision}</p>
          <p>Input drift over the last 7 days, compared with the training months (February and March 2020): {x.maintenance.drift.map((d) => `${FEATURE_WORDS[d.feature] ?? d.feature} ${d.level}`).join("; ")}.</p>
          <p className="small muted">A shift means the readings now look different from the training months, for example in another season. The weekly check then retrains the challenger on recent data; it replaces the champion only if it warns of at least as many breakdowns with no more false alarms.</p>
        </section>
        <section><h3>Inspection</h3>
          <p>In use: {x.inspection.in_use.name} (version {x.inspection.in_use.version}); image AUROC (how well it separates good from defective parts; 1 is perfect, 0.5 is guessing): {Object.entries(x.inspection.in_use.image_auroc).map(([k, v]) => `${PRODUCT_WORDS[k] ?? k} ${v}`).join(", ")}.</p>
          <p>Tested alongside: {x.inspection.challenger ? "yes" : "none at the moment"}.</p>
        </section>
        <Details summary="What champion, challenger and shadow mean">
          <p>The champion is the model in use: it raises the alarms. The challenger is scored on the same data at the same time (in shadow); its alarms are logged, never shown as warnings. It replaces the champion only if it gives no more false alarms per week and warns of no fewer failures.</p>
        </Details>
      </div>
    )}</Gate>
  );
}

type Env = { bundle: string; image?: string; models: Record<string, string>; prompts: Record<string, string>; at: string } | null;
function DeploymentsView() {
  const d = useData<{ dev: Env; test: Env; prod: Env; rollback_drill: { what: string; at: string; result: string } | null }>("platform/deployments.json");
  return (
    <Gate d={d}>{(x) => (
      <>
        <div className="envs">{(["dev", "test", "prod"] as const).map((e) => {
          const v = x[e];
          return (
            <section key={e} className="env"><h3>{e}</h3>
              {v ? (<dl className="small"><dt>Code version</dt><dd>{v.bundle}</dd>
                <dt>{e === "test" ? "Last tested" : "Deployed"}</dt><dd>{v.at.slice(0, 10)}</dd>
                {v.image && <><dt>Image</dt><dd>{v.image}</dd></>}
                {Object.entries(v.models).map(([k, val]) => (<Fragment key={k}><dt>{k}</dt><dd>{val}</dd></Fragment>))}
                {Object.entries(v.prompts).map(([k, val]) => (<Fragment key={k}><dt>{k}</dt><dd>{val}</dd></Fragment>))}</dl>)
                : <p className="small muted">Nothing deployed yet.</p>}
              {e === "test" && <p className="small muted">Approval by a reviewer is required before prod.</p>}
            </section>);
        })}</div>
        <p>Last rollback drill: {x.rollback_drill ? `${x.rollback_drill.what}, ${x.rollback_drill.result}.` : "none yet."}</p>
      </>
    )}</Gate>
  );
}

type Finding = { title: string; severity: string; impact: string; fix: string; evidence: string[]; locations: { file: string; line: number | null; checker: string }[] };
type Audit = { summary: string; findings: Finding[]; by_severity: Record<string, number>; dropped_without_evidence: number; evidence_count: number;
  evaluation?: { found: number; seeded: number; correct_findings: number; findings: number } } | null;

function AuditView() {
  const [which, setWhich] = useParam<"this" | "sample">("audit", "this", ["this", "sample"]);
  const a = useData<Audit>(which === "this" ? "platform/audit_this-platform.json" : "platform/audit_sample-plant.json");
  const [live, setLive] = useState<{ kind: "idle" } | { kind: "busy"; waking: boolean } | { kind: "error" } | { kind: "done"; a: Audit }>({ kind: "idle" });
  async function rerun() {
    setLive({ kind: "busy", waking: false });
    const t = setTimeout(() => setLive({ kind: "busy", waking: true }), 4000);
    try {
      const r = await fetch(`${API}/audit/sample`, { method: "POST", signal: AbortSignal.timeout(90000) });
      clearTimeout(t);
      if (!r.ok) throw new Error();
      setLive({ kind: "done", a: await r.json() });
    } catch { clearTimeout(t); setLive({ kind: "error" }); }
  }
  return (
    <>
      <div className="controls"><Segmented label="Repository" value={which} onChange={(v) => { setLive({ kind: "idle" }); setWhich(v); }}
        options={[{ value: "this", label: "This platform" }, { value: "sample", label: "Sample plant" }]} /></div>
      {which === "sample" && (<p><button type="button" className="link" onClick={rerun} disabled={live.kind === "busy"}>Run audit again</button>
        {live.kind === "busy" && <span role="status" className="muted"> {live.waking ? "Waking the service, this can take up to a minute." : "Loading"}</span>}
        {live.kind === "error" && <span role="alert"> The audit service is unavailable right now. The latest report below still applies.</span>}</p>)}
      {live.kind === "done" ? <AuditReport a={live.a} /> : <Gate d={a}>{(x) => <AuditReport a={x} />}</Gate>}
    </>
  );
}

function AuditReport({ a }: { a: Audit }) {
  if (!a) return <p>No audit report yet.</p>;
  return (
    <>
      <p>{a.findings.length} findings from {a.evidence_count} checker results: high {a.by_severity.high}, medium {a.by_severity.medium}, low {a.by_severity.low}. Findings without evidence dropped: {a.dropped_without_evidence}.</p>
      {a.evaluation && <p className="small">Against the {a.evaluation.seeded} problems planted in the sample: {a.evaluation.found} found; {a.evaluation.correct_findings} of {a.evaluation.findings} findings point to a planted problem.</p>}
      <ol className="findings">{a.findings.map((f, i) => (
        <li key={i}><strong>{f.title}</strong> <span className={`sev ${f.severity}`}>{f.severity}</span>
          <p>{f.impact}</p><p><em>Fix:</em> {f.fix}</p>
          <p className="small muted">Evidence: {f.locations.map((l, j) => (<span key={j}>{j ? "; " : ""}{f.evidence[j]} {l.checker} <code>{l.file}{l.line ? `:${l.line}` : ""}</code></span>))}</p></li>))}</ol>
    </>
  );
}

function PlatformDetails() {
  const inc = useData<{ title: string; what: string; system: string; budget: string; at: string }[]>("platform/incidents.json");
  const dl = useData<{ hours: number; p50: number | null; p95: number | null; histogram: number[] | null; bins: number[] }>("platform/delivery_delay.json");
  const use = useData<Record<string, { used: string; limit: string }> | null>("platform/usage.json");
  return (
    <Details summary="Details: incidents, runbooks, delivery time and free-tier use">
      <h3>Incidents, last 60 days</h3>
      <Gate d={inc}>{(x) => x.length === 0 ? <p>None.</p> : (
        <ul>{x.map((i) => (<li key={i.title}><strong>{i.title}</strong> ({fmtDateTime(i.at)}): {i.what} {i.system} Cost against the error budget: {i.budget}</li>))}</ul>)}</Gate>
      <p>What to do for each alert: <a href={`${REPO_BLOB}docs/runbook.md`}>runbook</a>.</p>
      <h3>Delivery time from sensor to score</h3>
      <Gate d={dl}>{(x) => x.hours === 0 ? <p>No data yet.</p> : (
        <p>Over {x.hours} hours: median {fmtNum(x.p50)} minutes, 95% of hours under {fmtNum(x.p95)} minutes.</p>)}</Gate>
      <h3>Free-tier use</h3>
      <Gate d={use}>{(x) => !x ? <p>No data yet.</p> : (
        <ul>{Object.entries(x).map(([k, v]) => <li key={k}>{k}: {v.used} of {v.limit}</li>)}</ul>)}</Gate>
    </Details>
  );
}
