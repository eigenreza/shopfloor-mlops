import { useEffect, useState } from "react";
import { API, Details, Gate, Guide, Intro, useData } from "../lib";

type Call = { tool: string; args: Record<string, unknown>; result: string };
type WorkOrder = { machine: string; machine_name: string; alarm_id: string; problem: string; suggested_action: string;
  priority: string; evidence: { alarm_start: string; duration_minutes: number; top_signals: string[] } };
type Answer = { answer: string; label: string | null; tool_calls: Call[]; work_order: WorkOrder | null; refused: boolean; error: string | null };
type DetailsData = { model: string; prompt_version: string; privacy: string;
  evaluation: Record<string, { passed: number; failed: number; not_recorded: number }> | null;
  limits: Record<string, number> };

const SUGGESTED = ["Is the machine OK?", "Which signals drove the last alarm?",
  "How early did the anomaly model warn before the May air leak?", "Which quality checks failed this week?",
  "What is an air leak in a compressor?"];
const KIND: Record<string, string> = { lay: "everyday questions", engineer: "engineering questions",
  refuse: "questions it must refuse or redirect", work_order: "work-order drafts" };

export function Assistant() {
  const initial = new URLSearchParams(location.search).get("q") ?? "";
  const [q, setQ] = useState(initial.slice(0, 400));
  const [state, setState] = useState<{ kind: "idle" } | { kind: "busy"; waking: boolean } | { kind: "error" } | { kind: "done"; a: Answer }>({ kind: "idle" });
  const det = useData<DetailsData>("assistant/details.json");

  async function ask(text: string) {
    const question = text.trim();
    if (!question) return;
    setState({ kind: "busy", waking: false });
    const t = setTimeout(() => setState({ kind: "busy", waking: true }), 4000);
    try {
      const r = await fetch(`${API}/assistant`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }), signal: AbortSignal.timeout(90000) });
      clearTimeout(t);
      if (r.status === 429) {
        const j = await r.json().catch(() => ({}));
        setState({ kind: "done", a: { answer: `The question limit is reached: ${j.detail ?? "please try again later"}.`, label: null, tool_calls: [], work_order: null, refused: true, error: null } });
        return;
      }
      if (!r.ok) throw new Error(String(r.status));
      setState({ kind: "done", a: await r.json() });
    } catch {
      clearTimeout(t);
      setState({ kind: "error" });
    }
  }
  useEffect(() => { if (initial) ask(initial); /* eslint-disable-next-line */ }, []);

  return (
    <>
      <Intro what="A digital helper for the maintenance team, powered by a language model. Ask about the machine, the product line or the platform in plain words; it looks up the plant's live data and answers. It is a real language model working on the replayed plant's data."
        how="Type a question and press Ask, or click one of the suggested questions." />
      <Guide title="How to use the assistant" items={[
        <><strong>What it knows:</strong> the machine's state, sensor readings, alarms and why they happened, past breakdowns, data quality checks, the data pipeline, the models in use, and the platform's documentation.</>,
        <><strong>Where answers come from:</strong> only from the plant's data, through read-only lookups. Open <em>How this was answered</em> under an answer to see exactly which data it looked up.</>,
        <><strong>Work orders:</strong> ask it to draft a work order for an alarm. You get a draft card to approve or reject; nothing is ever sent, and a person always decides.</>,
      ]} />
      <form className="ask" onSubmit={(e) => { e.preventDefault(); ask(q); }}>
        <label htmlFor="q" className="sr-only">Your question</label>
        <textarea id="q" rows={2} maxLength={400} value={q} placeholder="Why was there a warning yesterday?"
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(q); } }} />
        <div className="ask-row">
          <span className="small muted" aria-live="polite">{q.length} / 400</span>
          <button type="submit" className="primary" disabled={state.kind === "busy" || !q.trim()}>Ask</button>
        </div>
      </form>
      <ul className="suggest" aria-label="Suggested questions">
        {SUGGESTED.map((s) => (<li key={s}><button type="button" className="link" onClick={() => { setQ(s); ask(s); }}>{s}</button></li>))}
      </ul>
      <div aria-live="polite">
        {state.kind === "busy" && (<div role="status"><div className="progress" /><p className="muted">{state.waking ? "Waking the service, this can take up to a minute." : "Loading"}</p></div>)}
        {state.kind === "error" && <p role="alert">The assistant is unavailable right now. The rest of the site still works.</p>}
        {state.kind === "done" && <AnswerView a={state.a} />}
      </div>
      <Details summary="Details: how the assistant is tested, its limits and privacy">
        <Gate d={det}>{(d) => (
          <>
            <p>Language model: {d.model}. Prompt in production: {d.prompt_version}. It answers through read-only tools over the plant's data and never writes queries itself.</p>
            {d.evaluation ? (
              <ul>{Object.entries(d.evaluation).map(([k, v]) => (
                <li key={k}>{KIND[k] ?? k}: {v.passed} of {v.passed + v.failed} pass{v.not_recorded ? ` (${v.not_recorded} not yet recorded)` : ""}</li>))}</ul>
            ) : <p>No evaluation results yet.</p>}
            <p>Limits: questions up to {d.limits.question_characters} characters, at most {d.limits.tool_calls} tool calls and {d.limits.seconds} seconds per answer, {d.limits.per_visitor_per_hour} questions per visitor per hour and {d.limits.per_day} per day in total.</p>
            <p>{d.privacy}</p>
            <p>A work order is never sent. The assistant can only prepare a draft; a person approves or rejects it. Decisions are kept only in your browser; the service counts approvals and rejections anonymously, with no question text and no draft.</p>
          </>
        )}</Gate>
      </Details>
    </>
  );
}

function AnswerView({ a }: { a: Answer }) {
  return (
    <div className="answer">
      <p className="answer-text">{a.answer}</p>
      {a.label && <p className="small muted label">{a.label}</p>}
      {a.work_order && <WorkOrderCard w={a.work_order} />}
      {a.tool_calls.length > 0 && (
        <details className="details">
          <summary>How this was answered</summary>
          <ol className="small">{a.tool_calls.map((c, i) => (
            <li key={i}><code>{c.tool}({Object.entries(c.args).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ")})</code></li>))}</ol>
        </details>
      )}
    </div>
  );
}

function WorkOrderCard({ w }: { w: WorkOrder }) {
  const key = `sfm-wo-${w.alarm_id}-${w.problem.slice(0, 40)}`;
  const [decision, setDecision] = useState<string | null>(() => localStorage.getItem(key));
  function decide(d: "approved" | "rejected") {
    localStorage.setItem(key, d);
    setDecision(d);
    fetch(`${API}/assistant/decision`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ decision: d }) }).catch(() => undefined);
  }
  return (
    <section className="card workorder" aria-label="Work-order draft">
      <h3>Work-order draft</h3>
      <dl>
        <dt>Machine</dt><dd>{w.machine_name} ({w.machine})</dd>
        <dt>Problem</dt><dd>{w.problem}</dd>
        <dt>Evidence</dt><dd>Alarm {w.alarm_id}, {w.evidence.duration_minutes} minutes; {w.evidence.top_signals.join(", ")}</dd>
        <dt>Suggested action</dt><dd>{w.suggested_action}</dd>
        <dt>Priority</dt><dd>{w.priority}</dd>
      </dl>
      {decision ? <p><strong>{decision === "approved" ? "Approved" : "Rejected"}</strong> in this browser.</p> : (
        <div className="row"><button type="button" className="primary" onClick={() => decide("approved")}>Approve</button>
          <button type="button" onClick={() => decide("rejected")}>Reject</button></div>
      )}
      <p className="small muted">Your decision is saved only in this browser. The work order is not sent.</p>
    </section>
  );
}
