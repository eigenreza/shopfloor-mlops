# Infrastructure

Infrastructure as code with Terraform. State is kept on the operator's machine, one state per environment, and never committed; Azure is reached with the operator's own sign-in or, from GitHub Actions, with short-lived OIDC credentials, so no Azure secret is stored anywhere.

## Modules

| Module | What it creates |
|---|---|
| `infra/modules/azure_platform` | resource group; App Service plan F1; Linux web app for the API with a system-assigned managed identity, HTTPS only, TLS 1.2, HTTP/2, logs, CORS for the site; IoT hub (Free tier, one unit) with a listen-only shared access policy and a consumer group; the role "IoT Hub Data Reader" for the web app's identity |
| `infra/modules/azure_identity` | Entra application and service principal for automation; federated credentials for the GitHub environments `test` and `prod`, and for `main`; Contributor, and a role-assignment right limited by a condition to the two IoT hub data-plane roles |
| `infra/modules/databricks_env` | schema `sfm_<env>`, volumes `raw` and `artifacts`, grants per role, a secret scope with read access for the pipeline identity |
| `infra/modules/github_repo` | environments `test` and `prod`, a required reviewer and a `main`-only deployment policy for `prod`, repository variables, the one repository secret |
| `infra/modules/aks` | a pattern only: an AKS cluster behind `enable_aks`, which the cost guard rejects; validated, never planned |

## Environments

`infra/envs/dev`, `infra/envs/test` and `infra/envs/prod` are root modules, each with its own state. dev and test create only their Databricks schema; prod also creates the Azure resources and the GitHub settings.

## Bootstrap (once, by the subscription owner)

1. `az login` as the subscription owner.
2. `cd infra/bootstrap && terraform init && terraform apply -var subscription_id=...`
3. The output is the automation identity's client id. It goes into the GitHub repository variables (`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`).

The bootstrap's own state stays with the owner; it contains no secret, only resource ids.

## State and secrets

- State files stay on the operator's machine and are never committed (`*.tfstate` is ignored by git).
- Sensitive inputs (the Databricks credential, the GitHub token) come from `TF_VAR_` environment variables on the operator's machine and are marked sensitive, so plans never print them.
- GitHub Actions reaches Azure with OIDC through the same identity; the only Azure secret is the IoT hub's listen-only connection, stored as a repository secret for the scheduled runs and rotated by the runbook in [security and governance](security-and-governance.md).
- The gateway never holds a stored device key: each scheduled run creates a short-lived certificate and registers its thumbprint on the device identity through Entra ID.

## Plan, check, then apply

```
cd infra/envs/prod
python ../../../scripts/plan_check.py && terraform apply plan.tfplan
```

`plan_check.py` plans, prints a short summary (resource types and actions only, never values) and runs the cost guard on the plan; the apply uses exactly the plan that passed. CI checks every change under `infra/` without state: format, validate, tflint, checkov and the cost-guard tests.

## Cost guard

`infra/policy/cost_guard.rego` fails any plan that would create or change an Azure resource outside the free allowlist: resource group, App Service plan F1, Linux web app, IoT hub F1 with one unit (with its listen policy and consumer group), role assignments, and the Entra application, service principal and federated credentials. Only one Free IoT hub may be created. Its tests (`cost_guard_test.rego`) prove that an F1 plan passes and that an S1 plan, a Key Vault, a storage account, AKS, a paid hub SKU and a second hub unit fail. Its tests run in CI, and the policy runs on the plan before every apply.

## Drift

`python ../../../scripts/drift_check.py` in an environment folder plans with no code change; any planned change means someone changed infrastructure outside code, and it fails with the changed addresses. It runs where the state is.

## Boundary between Terraform and the bundle

Terraform owns schemas, volumes, grants, secret scopes, Azure resources and GitHub settings. The Databricks Asset Bundle owns pipelines, scheduled runs, the serving endpoint and model registration. Neither touches the other's objects.

## Checks

`terraform fmt`, `terraform validate` for every module and root, tflint, checkov (with each skipped check and its reason in `infra/.checkov.yml`), and the cost-guard policy tests run in CI.
