import arch from "../../../docs/architecture.svg?url";
import { API, REPO } from "../lib";

const DOC = `${REPO}/blob/main/docs/`;

export function HowItWorks() {
  return (
    <article className="doc">
      <h1>About</h1>
      <h2>What is this?</h2>
      <p>shopfloor-mlops is a working example of artificial intelligence in a factory, from the machine on the floor to the screen of the people who run it. It runs live, around the clock, on real data recorded from industrial equipment.</p>
      <p>It does four things a plant cares about:</p>
      <ul>
        <li><strong>Warns before breakdowns.</strong> It watches a compressor's sensors and raises a warning when they drift away from normal, so maintenance can be planned instead of rushed.</li>
        <li><strong>Finds faulty products.</strong> A camera model checks each product and marks where a defect is.</li>
        <li><strong>Lowers the power bill.</strong> It plans energy-heavy work for the cheapest hours of the day.</li>
        <li><strong>Answers questions.</strong> A language-model assistant answers the maintenance team in plain words, from the plant's own data, and can draft work orders for a person to approve.</li>
      </ul>
      <p>Behind it is the full engineering a real plant needs to trust these results: data collection from the machine, a cloud data platform, automatic quality checks, tested and versioned models, safe releases, and monitoring.</p>

      <h2>Is it real or simulated?</h2>
      <p>The data is real; the factory is simulated. There is no physical plant: real recordings (a compressor's sensors and its reported breakdowns, photos of products with real defects, a plant's power use) are played back on today's clock, as if they were happening now. Everything that handles the data is real: the cloud services, the data platform, the models, the checks and the language-model assistant run around the clock, every 15 minutes, on free tiers. Pages mark played-back data with a <span className="tag">Replay</span> label.</p>

      <h2>How it works, step by step</h2>
      <img className="arch" src={arch} width={960} height={420}
        alt="Architecture: the controller and edge gateway on the plant side send telemetry to the IoT hub; a consumer checks and lands it in the lakehouse; pipelines, dbt and models produce scores; the API and the static site show results; Terraform and GitHub Actions deliver everything." />
      <ol>
        <li><strong>Machine controller (simulated).</strong> Plays the compressor recording back minute by minute, the way a real controller exposes its sensor values.</li>
        <li><strong>Edge gateway.</strong> A small program that would sit next to the machine: it reads the values, sums them up per minute, keeps them safely if the connection drops, and sends them to the cloud with its own short-lived certificate.</li>
        <li><strong>IoT hub.</strong> The cloud entry point for machine data (Azure IoT Hub).</li>
        <li><strong>Checks at the door.</strong> Each batch is checked against an agreed format and plausible ranges; a batch that fails is set aside, never used.</li>
        <li><strong>Lakehouse.</strong> A data platform (Databricks) that cleans the data every hour, computes the inputs the models need, and runs the models to score the machine's health.</li>
        <li><strong>Site and service.</strong> This site is refreshed daily from the results; a small web service answers the assistant, the audit and image uploads.</li>
        <li><strong>Delivery.</strong> Every change is tested automatically in a temporary copy of the platform and reaches production only after a person approves it.</li>
      </ol>

      <h2>How to use this site</h2>
      <ul>
        <li><strong>Overview:</strong> whether the machine and the product line are fine right now, with the last 7 days of the machine's health score.</li>
        <li><strong>Machine health:</strong> pick a period and a warning method to see whether it would have warned before each real breakdown, how early, and how often it raised a false alarm.</li>
        <li><strong>Inspection:</strong> pick a product and how strict the check is; click a photo to see where a defect may be, or try your own photo.</li>
        <li><strong>Energy:</strong> pick a day and how flexible production is to see the cheaper schedule and the saving.</li>
        <li><strong>Assistant:</strong> ask about the machine, the product line or the platform; it answers from the data and can draft a work order for you to approve.</li>
        <li><strong>Platform:</strong> the engineering behind the site: data freshness, quality checks, models in use, releases and an AI audit you can run live.</li>
      </ul>
      <p>Every page has a short "How to read this page" box at the top. "Details" opens the full numbers behind a view. Every view can be shared: the address keeps your choices.</p>

      <h2>For engineers</h2>
      <ul>
        <li><strong>Edge and ingestion:</strong> OPC UA controller simulation replaying MetroPT-3; Python edge gateway with a SQLite store-and-forward outbox, 1-minute aggregation and a message budget; Azure IoT Hub (MQTT) with one-hour X.509 device certificates registered through Entra ID; Event Hubs consumer with per-partition checkpoints.</li>
        <li><strong>Data:</strong> landing checks (data contract and Great Expectations) with quarantine; Databricks Lakeflow declarative pipelines for bronze and silver with expectations; dbt for gold tables and tests; a historian migration (TimescaleDB) for the history before go-live.</li>
        <li><strong>Models:</strong> rules, an isolation-forest anomaly model and a LightGBM early-warning classifier on shared window features; thresholds tuned to a false-alarm budget on a held-out month and frozen; five breakdowns in 2020 and 2022 scored once as untouched test sets. Visual inspection with a patch-based detector exported to ONNX (also runs in the browser) and conformal thresholds. MLflow with Unity Catalog, champion and challenger aliases, shadow scoring, PSI drift and a weekly promotion rule.</li>
        <li><strong>Agents:</strong> a LangGraph assistant over read-only tools (also exposed through MCP) with guardrails, rate limits and an evaluation set; an audit agent whose language model only groups and explains the output of deterministic checkers (Terraform, workflows, dbt, grants, secrets, operations, Checkov), so every finding cites a file and line.</li>
        <li><strong>Platform:</strong> Terraform modules for dev, test and prod, Databricks Asset Bundles, GitHub Actions CI/CD with an ephemeral test environment and a protected prod approval, policy as code against paid resources, gitleaks, Checkov, Trivy and an SBOM in CI, Helm on kind, service-level objectives, alerts, runbooks and incident drills.</li>
      </ul>
      <p>Read more: <a href={`${DOC}architecture.md`}>architecture</a>, <a href={`${DOC}data-pipeline.md`}>data pipeline</a>, <a href={`${DOC}mlops.md`}>MLOps</a>, <a href={`${DOC}monitoring-and-slos.md`}>monitoring and service levels</a>, <a href={`${DOC}agents-and-llmops.md`}>agents</a>, <a href={`${DOC}security-and-governance.md`}>security</a>, <a href={`${DOC}decisions.md`}>design decisions</a>, <a href={`${DOC}model-cards`}>model cards</a> and the <a href={`${DOC}glossary.md`}>glossary</a> of terms used on this site.</p>

      <h2>Who built it?</h2>
      <p>Created by <strong>Reza Azad Gholami</strong>. The full source code, documentation and results are open on <a href={REPO}>GitHub</a> under the MIT licence.</p>

      <h2>Questions</h2>
      <h3>Why a replay?</h3>
      <p>Real factory data with documented failures is rarely public. This site plays back a public recording of a compressor on today's clock, as if it were running now, and sends it through the same path a plant's data would take: a controller, an edge gateway, a cloud IoT hub, a lakehouse (a data platform that stores raw files and clean tables in one place) and the models. When the recording ends it starts again, labeled "Replay cycle 2"; from then on the models have seen the data.</p>
      <h3>Where does the data come from?</h3>
      <p>The sensor data comes from the air production unit of a metro train in Porto (MetroPT-3, 2020, and MetroPT2, 2022), used here as a stand-in for a factory's compressed-air unit, a common utility in plants. The product images come from a public inspection benchmark (VisA). The "plant" is the combination of the two. Sources and licences are in the repository's data notice.</p>
      <h3>How were the warning methods tested?</h3>
      <p>The recordings contain five reported breakdowns that the models never saw while being built: three in 2020 and two in 2022. All settings were fixed before these periods were looked at, and each period was scored once, so the results show how each method would really have done. They are shown breakdown by breakdown on the Machine health page.</p>
      <h3>Why does the model never act alone?</h3>
      <p>Alarms and inspection verdicts support people, they do not replace them. Borderline parts go to a person, and the assistant can only draft a work order: a person approves or rejects it.</p>
      <h3>What runs where?</h3>
      <p>The plant side runs in short scheduled bursts every 15 minutes: the controller and gateway send everything that became due since the last run. Data lands in a Databricks lakehouse, where pipelines, quality checks and scoring run every hour. This site is static and is refreshed daily; a small service on Azure answers the assistant, the audit on the sample plant and image uploads.</p>
      <h3>What is free, and how?</h3>
      <p>Everything runs on free tiers: GitHub Pages and Actions, Databricks Free Edition, Azure App Service F1 and IoT Hub Free, and the Groq free tier for the language model. A policy check fails any infrastructure change that would create a paid resource.</p>
      <p><a href={REPO}>Source code and documentation on GitHub</a></p>
    </article>
  );
}

export function DataAndApi() {
  const base = `${location.origin}${import.meta.env.BASE_URL}data/`;
  return (
    <article className="doc">
      <h1>Data and API</h1>
      <h2>Published data</h2>
      <p>Everything this site shows is published as static JSON files with a manifest of checksums at <code>{base}manifest.json</code>. Times are UTC; replayed events carry their original dataset date.</p>
      <ul>
        <li><code>overview/status.json</code>, <code>overview/health_7d.json</code>: current status and the last 7 days.</li>
        <li><code>health/&lt;period&gt;_&lt;approach&gt;.json</code>, <code>health/&lt;period&gt;_table.json</code>: scores, alarms and the comparison per period (7d, 30d, test2020, test2022) and approach (rules, anomaly, early).</li>
        <li><code>inspection/&lt;product&gt;.json</code>: gallery, thresholds and evaluation per product.</li>
        <li><code>platform/*.json</code>: pipelines, quality, models, deployments, audits, incidents.</li>
      </ul>
      <h2>API</h2>
      <p>The service at <code>{API}</code> documents itself at <a href={`${API}/docs`}>{API}/docs</a> (OpenAPI). It answers <code>/health</code>, <code>/status</code>, <code>/scores</code>, <code>/score</code>, <code>/inspect</code>, <code>/catalog/search</code>, <code>/assistant</code> and <code>/audit/sample</code>. Requests are rate-limited per visitor and the service accepts calls from this site only.</p>
      <h2>Licences</h2>
      <p>Code: MIT. Sensor data: MetroPT-3 (UCI Machine Learning Repository) and MetroPT2 (Zenodo), CC BY 4.0. Images: VisA (Amazon Science), CC BY 4.0.</p>
    </article>
  );
}
