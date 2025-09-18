# Environments and CI/CD

## Environments

| Environment | What it is | Data |
|---|---|---|
| dev | Docker Compose on a laptop plus the Databricks `dev` target (schema `sfm_dev`) | fixtures and the local replay |
| test | created for each run of the delivery workflow: bundle deployed to `sfm_test`, then torn down | fixtures |
| prod | schema `sfm_prod`, the Azure resources, the IoT hub, the serving endpoint and the site | the live replay |

The Databricks Asset Bundle (`databricks.yml`) has the three targets. Terraform creates the schemas, volumes, grants and secret scopes; the bundle owns pipelines, scheduled runs, the serving endpoint and model registration.

## Workflows

| Workflow | Trigger | What it does |
|---|---|---|
| `ci` | every push, by hand | lint, unit tests, integration tests with a real broker and historian, dbt on DuckDB, Terraform checks and the cost-guard policy, secret and vulnerability scanning, web checks, agent and audit evaluations on recorded responses, the Helm chart on kind with a rolling update and a rollback |
| `delivery` | push to `main`, by hand | test environment (deploy, run the pipeline on fixtures, dbt build and tests, integration tests, tear down), audit check, then prod after a required reviewer approves the protected `prod` environment |
| `replay` | every 15 minutes | controller and gateway burst, consumer, inspection batch |
| `publish` | daily | site data from gold tables, checks, Pages deployment |
| `weekly` | weekly | audit of this repository, a warning before the Databricks credential expires, keepalive for scheduled workflows, removal of history older than 60 days |

Every workflow that touches Databricks is in one concurrency group, so a test deployment never overlaps a scheduled run (the free workspace allows at most five concurrent tasks). Paths that a pull request would trigger are exercised with by-hand runs.

## Approval before prod

The `prod` GitHub Environment requires a reviewer and accepts deployments from `main` only. Its secrets (the IoT hub's listen-only connection and the Databricks credential) are visible to prod runs only.

## Rollback

| What | How | Drill |
|---|---|---|
| Bundle | run `delivery` by hand with the previous commit as `ref`: the previous bundle version is deployed through the same test and approval steps | once before handover |
| Model | move the `champion` alias back to the previous version; the alias log keeps every move | run and recorded (`results/registry/drills.json`) |
| Prompt | move the `production` alias of the prompt back | run and recorded (`results/registry/drills.json`) |
| Container image | `helm rollback` to the previous revision | in every CI run on kind |

## Releases

Each deployment records its bundle version, image digest, model versions and prompt versions in the published `deployments.json`, with a rolling 60 days of history. The Platform tab shows what runs in each environment.
