# Mapping to common enterprise tools

This platform runs on free tiers. Most plants would use some paid services instead; the concepts transfer one to one. "Deployed" means it runs in this project; "pattern" means the code or design is here but it is not deployed, because it would cost money.

| Need | Used here | Usual paid counterpart | Status here |
|---|---|---|---|
| Orchestration of data pipelines | Lakeflow Jobs and GitHub Actions | Azure Data Factory, Fabric Data Factory | deployed |
| Catalogue, lineage, access control | Unity Catalog grants, tags and lineage; dbt docs as the catalogue | Microsoft Purview | deployed |
| Secrets for automation | GitHub OIDC and the operator's own Azure sign-in (no stored Azure secret); sensitive Terraform inputs from environment variables | Azure Key Vault | deployed; a Key Vault module pattern is in the blueprint, disabled by the cost guard |
| Event streaming from devices | the IoT hub's built-in Event Hubs-compatible endpoint | a separate Event Hubs namespace | deployed |
| Container platform | Helm chart tested on `kind` in CI | Azure Kubernetes Service (AKS) | pattern: `infra/modules/aks` validates, the cost guard rejects it |
| Model training, registry, serving | MLflow on Databricks (Unity Catalog models, aliases, serving endpoint) | Azure Machine Learning | deployed |
| Raw and curated storage | Unity Catalog volumes and Delta tables | Azure Storage (ADLS Gen2) | deployed (managed by Databricks) |
| Monitoring and alerting | published monitoring tables, `alerts.json`, failed workflow notifications | Azure Monitor, Grafana | deployed (no paid monitoring) |
| API hosting | App Service F1 | App Service Basic or Premium, Container Apps | deployed (F1: sleeps when idle, no Always On) |
| Language model | Groq free tier | Azure OpenAI | deployed |

The free tiers shape a few things: a single IoT hub for prod only, a CPU serving endpoint that scales to zero, at most five concurrent tasks in the workspace, and a language model with daily limits. None of these change the design; they change only capacity.
