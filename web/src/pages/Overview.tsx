import { ScoreChart } from "../charts";
import { AUTHOR, Details, Gate, Guide, REPO, ReplayTag, fmtDatasetDate, fmtNum, fmtTime, minutesSince, setParams, useData } from "../lib";

type Alarm = { id: string; start: string; end: string; top_signals: string[]; dataset_start: string };
type Status = {
  state: "normal" | "warning" | "alarm"; warnings_24h: number; warnings_7d: number; open_alarm: Alarm | null;
  last_data_utc: string | null; last_dataset_minute: string | null; replay_cycle: number;
  energy?: { date: string; saving_nok: number; saving_share: number | null };
  line: { parts_checked_today: number; parts_rejected: number; rejected_share: number | null; defect_share_assumed: number };
};
type View = { points: { t: string; s: number }[]; threshold: number; alarms: Alarm[];
  failures: { id: string; start: string; end: string; label: string }[]; start: string; end: string };

const COLOR = { normal: "var(--normal)", warning: "var(--warning)", alarm: "var(--alarm)" };
const WORD = { normal: "Normal", warning: "Warning", alarm: "Alarm" };

function sentence(s: Status): string {
  if (s.state === "alarm") return "A failure has been reported on the compressor. Maintenance is under way.";
  if (s.state === "warning" && s.open_alarm) {
    const why = s.open_alarm.top_signals[0] ? `: ${s.open_alarm.top_signals[0]} is outside its normal range` : "";
    return `Warning since ${fmtTime(s.open_alarm.start)}${why}.`;
  }
  return s.warnings_24h === 0
    ? "The compressor is running normally. No warnings in the last 24 hours."
    : `The compressor is running normally. ${s.warnings_24h} warning${s.warnings_24h === 1 ? "" : "s"} in the last 24 hours.`;
}

const START: { tab: string; title: string; text: string }[] = [
  { tab: "health", title: "Machine health", text: "See whether three warning methods would have caught real breakdowns, and how many hours ahead." },
  { tab: "inspection", title: "Inspection", text: "Click a product photo to see where the model finds a defect, or upload your own photo." },
  { tab: "energy", title: "Energy", text: "See how moving energy-heavy batches to cheaper hours lowers the electricity bill." },
  { tab: "assistant", title: "Assistant", text: "Ask about the machine in plain words, for example \"Is the machine OK?\"" },
  { tab: "platform", title: "Platform", text: "Look behind the scenes: data flow, quality checks, models, releases and an AI audit." },
  { tab: "how", title: "About", text: "What this project is, how it works and who built it." },
];

function Hero() {
  return (
    <section className="hero" aria-label="About this site">
      <h1>A live AI system for a factory, running on real industrial data</h1>
      <p className="lead">This site shows how artificial intelligence can look after a factory day to day. It watches a compressor's sensors and warns before it breaks down, checks products from a camera and marks defects, plans electricity use for lower cost, and answers questions about the plant in plain words.</p>
      <p>There is no physical factory behind this site. It is a <strong>simulated plant built from real recordings</strong>: real sensor data, real breakdowns and real product photos are played back on today's clock, so the site updates as if the plant were running right now. The software and cloud services that process the data are real and run around the clock.</p>
      <div className="real-sim">
        <section aria-label="What is real">
          <h2>Real</h2>
          <ul>
            <li><strong>Sensor readings and breakdowns</strong> recorded from the air compressor of a metro train in Porto, with the breakdowns its maintenance team reported.</li>
            <li><strong>Product photos</strong> of circuit boards, capsules and cashews with real defects, from a public inspection dataset.</li>
            <li><strong>Electricity prices</strong> for Oslo, the actual prices for each day.</li>
            <li><strong>The whole data chain</strong>: every 15 minutes the data travels through real cloud services (Azure, Databricks), where it is checked, stored and scored by the models; the assistant is a real language model.</li>
          </ul>
        </section>
        <section aria-label="What is simulated">
          <h2>Simulated</h2>
          <ul>
            <li><strong>The factory itself.</strong> A software stand-in for the machine's controller plays the compressor recording back minute by minute. Pages mark this with a <ReplayTag /> label.</li>
            <li><strong>The product line.</strong> The photos are sent through the camera check one per minute; 2 in 100 come from defective parts.</li>
            <li><strong>The plant's power use.</strong> A recorded profile from a steel plant, with example batches that can be moved in time.</li>
            <li><strong>Work orders.</strong> The assistant drafts them for a person to approve; nothing is sent anywhere.</li>
          </ul>
        </section>
      </div>
      <p className="small"><strong>For engineers:</strong> an end-to-end reference build of industrial MLOps: OPC UA controller simulation, an edge gateway with a store-and-forward outbox, Azure IoT Hub with X.509 device certificates, landing checks (data contract and Great Expectations), a Databricks lakehouse (Lakeflow, dbt, MLflow and Unity Catalog with champion and challenger aliases), conformal thresholds, a LangGraph assistant and audit agent behind a FastAPI service, Terraform and Asset Bundles, and GitHub Actions with a protected prod approval. See <a href="?tab=how" onClick={(e) => { e.preventDefault(); setParams({ tab: "how" }); scrollTo(0, 0); }}>About</a> for the architecture and the evaluation method.</p>
      <p className="byline">Created by <strong>{AUTHOR}</strong> · <a href={REPO}>Source code and documentation on GitHub</a></p>
    </section>
  );
}

export function Overview() {
  const status = useData<Status>("overview/status.json");
  const health = useData<View>("overview/health_7d.json");
  return (
    <>
    <Hero />
    <Gate d={status}>{(s) => (
      <>
        <p className="context">Right now · compressed-air unit and product line</p>
        <h2 className="status">
          <span className="state-word" style={{ color: COLOR[s.state] }}>
            <span className="dot" style={{ background: COLOR[s.state] }} aria-hidden="true" />{WORD[s.state]}
          </span>{" "}
          {sentence(s)} <ReplayTag cycle={s.replay_cycle} />
        </h2>
        {s.state === "warning" && (
          <p><button type="button" className="link" onClick={() => setParams({ tab: "assistant", q: `Draft a work order for the warning that started at ${fmtTime(s.open_alarm!.start)}` })}>
            Draft a work order for this warning</button></p>
        )}
        <Gate d={health}>{(h) => (
          h.points.length === 0 ? <p className="muted">No data for this period yet.</p> :
          <ScoreChart points={h.points} threshold={h.threshold} alarms={h.alarms} failures={h.failures}
            color="#1C1C1A" clock="replay" start={h.start} end={h.end}
            alt={`Health score over the last 7 days. ${h.alarms.length} alarm${h.alarms.length === 1 ? "" : "s"}; ${h.failures.length} reported failure${h.failures.length === 1 ? "" : "s"}.`} />
        )}</Gate>
        <div className="numbers">
          <div><div className="label">Warnings this week</div><div className="value">{s.warnings_7d}</div></div>
          <div><div className="label">Data delay</div><div className="value">{(() => {
            const m = minutesSince(s.last_data_utc);
            return m === null ? "No data yet" : m < 120 ? `${m} minutes` : `${fmtNum(m / 60, 1)} hours`;
          })()}</div></div>
          <div><div className="label">Parts checked today</div><div className="value">
            {fmtNum(s.line.parts_checked_today)}{s.line.rejected_share !== null && `, ${fmtNum(s.line.rejected_share * 100, 1)}% rejected`}</div></div>
        </div>
        {s.energy && (() => {
          const today = new Date().toLocaleDateString("en-CA", { timeZone: "Europe/Oslo" });
          const which = s.energy.date > today ? "Tomorrow's" : s.energy.date === today ? "Today's" : "The latest";
          return <p className="small">{which} energy plan saves an estimated {fmtNum(s.energy.saving_nok)} NOK.</p>;
        })()}
        <Guide items={[
          <><strong>The coloured word at the top</strong> is the replayed machine's state now: <span style={{ color: COLOR.normal }}>Normal</span> (all fine), <span style={{ color: "#8A5200" }}>Warning</span> (readings look unusual, worth a check soon) or <span style={{ color: COLOR.alarm }}>Alarm</span> (a breakdown has been reported). The <em>Replay</em> label means the reading comes from the recording, played back on today's clock; <em>Replay cycle 2</em> means the recording has started over.</>,
          <><strong>The chart</strong> shows the machine's health score over the last 7 days. The higher the line, the further the sensors are from normal behaviour. If the line stays above the dashed <em>Alarm threshold</em> for 10 minutes, a warning starts; warnings appear as shaded areas. Hatched areas mark breakdowns reported by maintenance.</>,
          <><strong>Warnings this week</strong> counts the warnings raised in the last 7 days. <strong>Data delay</strong> is how long ago the newest reading arrived through the cloud; up to about an hour is normal, because the data is collected every 15 minutes and processed every hour. <strong>Parts checked today</strong> is how many products of the simulated line the camera check has judged since midnight, and the share it rejected.</>,
        ]} />
        <section className="start" aria-label="Start here">
          <h2>Start here</h2>
          <ul className="cards">{START.map((c) => (
            <li key={c.tab}><button type="button" onClick={() => { setParams({ tab: c.tab }); scrollTo(0, 0); }}>
              <strong>{c.title} →</strong><span>{c.text}</span></button></li>))}</ul>
        </section>
        <Details summary="Details: what this page shows">
          <p>The compressed-air unit keeps a plant's air network at pressure for machines, valves and tools. When it stops, the machines that depend on it stop too.</p>
          <p>The health score shows how far the unit's sensor readings are from normal behavior; higher means less normal. A warning is raised when the score stays above the threshold for 10 minutes in a row, and clears after an hour below it. The threshold was set once on data from before go-live and then frozen.</p>
          <p>The product line count replays test images from a public inspection benchmark through the inspection model, one part per minute; 2 in 100 parts are drawn from the defective images.</p>
          <p><strong>About the data.</strong> The sensor data comes from the air production unit of a metro train in Porto, used here as a stand-in for a factory's compressed-air unit, a common utility in plants. The product images come from a public inspection benchmark (VisA). The "plant" is the combination of the two, replayed on today's clock. Last data point: dataset date {s.last_dataset_minute ? fmtDatasetDate(s.last_dataset_minute) : "not available"}.</p>
        </Details>
      </>
    )}</Gate>
    </>
  );
}
