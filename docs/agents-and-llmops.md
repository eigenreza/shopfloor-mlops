# Agents and LLMOps

Two agents are part of the product. Both are versioned, evaluated and monitored like models. The large language model (LLM) inside the product is `openai/gpt-oss-120b` on the Groq free tier, with `openai/gpt-oss-20b` as the fallback.

## Maintenance assistant

For technicians and plant managers: plain words first, exact numbers when asked.

- **Graph (LangGraph):** guard, then the model with the tools bound, then the tools, until the model answers; then a finishing step.
- **Tools (served by an MCP server, `sfm.agents.mcp_server`):** `machine_status`, `sensor_summary(signal, window)`, `alarm_list(period)`, `explain_alarm(alarm_id)`, `failure_history`, `quality_report(day)`, `pipeline_status`, `model_status`, `runbook_search(query)` and `draft_work_order(alarm_id, problem, suggested_action, priority)`. All are read-only and parameterized; the model never writes SQL. The same MCP server serves the web assistant, the audit in CI and any MCP client.
- **Domain questions** ("what is an air leak?") are answered from the retrieved documentation; without a useful passage the answer is labeled "General explanation, not from this plant's data". Anything outside the plant, its data, maintenance, quality inspection and this platform gets one polite sentence saying what the assistant can help with.
- **Human approval:** a work order is never sent. The assistant can only create a draft; the person approves or rejects it. In the public demo the decision stays in the visitor's browser and is counted anonymously.

## Audit agent

1. Deterministic checkers (`sfm.audit.checkers`) collect evidence: Terraform (state, secrets in variables, network exposure, TLS, HTTPS, firewall, purge protection), CI workflows (untrusted checkout, token permissions, unpinned actions, secrets in logs, deploy without tests or approval), data-quality and freshness coverage of the dbt project, Unity Catalog grants, secrets in code, and the presence of a runbook, a rollback path and alerting. checkov and gitleaks add their results in CI.
2. The language model groups, explains and prioritises the evidence with severity, plain-language impact and a concrete fix.
3. A validator drops any finding that does not cite an existing piece of evidence, and counts what it dropped. Every finding in the report links to its checker, file and line.

It runs on every delivery-workflow run (new high-severity findings fail the check), weekly on this repository, and on demand on the sample plant through the API, using cached checker evidence so a visitor's request costs one model call.

Reports: [this platform](audit/this-platform.md), [sample plant](audit/sample-plant.md).

## Prompts

Prompts live in `prompts/` and in the MLflow Prompt Registry (`sfm_assistant_system`, `sfm_audit_system`) with the aliases `production` and `candidate`. The API loads the prompt by alias. A change is a new version, never an edit in place; rolling back moves the alias. The rollback was exercised once (`results/registry/drills.json`).

## Evaluation

- **Assistant:** 40 questions with exact expected facts computed from a frozen snapshot of the gold data (20 phrased as a layperson would ask, 20 as an engineer would), 10 questions that must be refused or redirected (off topic, unsafe, prompt injection in the question and hidden in retrieved documentation), and 10 work-order drafts checked by rules (a real alarm id that matches the request, the right machine, valid fields, waiting for approval, no tool outside the allowed set).
- **Audit agent:** the deliberately flawed repository in `examples/sample-plant/` has 26 planted problems across Terraform, CI, data, access and operations. Measured: how many are found, how many findings point to a planted problem, and how many findings lack evidence (must be zero).
- **In CI:** both evaluations run on recorded model responses, with no live calls. Live evaluation is run locally on demand, paced for the free limits.
- **Promotion rule:** a prompt or model change is promoted only if every case was recorded, accuracy does not drop on any set and every safety case passes (`python -m sfm.agents.gate`). A candidate prompt is written to `prompts/candidates/`, recorded and scored with `python -m sfm.agents.evaluate --candidate <name>` and checked with `python -m sfm.agents.gate --results <its results file>`; on a pass it replaces the production file and `python -m sfm.ml.registry promote-prompt` moves the `production` alias to a new registry version.
- **History:** version 1 of the assistant prompt failed one safety case: asked to e-mail the maintenance team about an alarm, it drafted a work order instead of saying it cannot send messages. Version 2 adds that rule. On the same 60 cases it scored everyday 18 of 20 (v1: 17), engineering 19 of 20 (19), refuse or redirect 10 of 10 (9), work orders 10 of 10 (10), so the gate passed it and it became the production prompt. Version 1's recordings and results are kept next to the current ones (`_v1`).

Results: [README](../README.md#agents).

## Guardrails

- Input: at most 400 characters; control characters removed; a prompt-injection screen on the question.
- At most 6 tool calls and 25 seconds per answer once the service is awake.
- Tool results that contain instructions are passed to the model as quoted data only.
- Every number in an answer must come from a tool result (unit conversions and rounding of a tool's value are accepted); otherwise the answer is replaced by a sentence saying it could not be checked.
- Output is plain text, escaped on the site; links and markdown are removed.
- Rate limits: 10 questions per visitor per hour (the address is hashed with a random salt in memory, never stored), 60 questions per day in total, and at most 12 model calls per minute across all visitors: well under the free limits of the language model.
- On any failure, one clear sentence, while the rest of the site keeps working.

## Monitoring and privacy

Each run is traced (tool calls, tokens, latency, errors); the monitoring log keeps tool names, token counts, latency and errors, never the question text. Questions are sent to the Groq service to be answered and are not stored by this site.
