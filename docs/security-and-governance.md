# Security and governance

## Identities and secrets

- **No long-lived Azure secrets.** GitHub Actions reaches Azure with OIDC through federated credentials on one automation identity, and Terraform runs with the operator's own `az login`; there are no client secrets.
- **Least privilege.** The automation identity is Contributor on the subscription and may assign only two roles (IoT Hub Data Reader, IoT Hub Registry Contributor), enforced by a role-assignment condition.
- **Managed identity.** The API's system-assigned identity reads device twins through Microsoft Entra ID with the role IoT Hub Data Reader; it holds no key.
- **Device credentials.** Each scheduled replay run creates a short-lived X.509 certificate, registers its thumbprint on the device identity through Entra ID, sends, and discards the key. No device key is stored.
- **The one Azure secret:** the IoT hub's listen-only policy key, which the built-in Event Hubs-compatible endpoint requires. Terraform writes it as a repository secret in GitHub, for the scheduled runs; it is also in the prod state, which stays on the operator's machine.
- Secrets are never printed or logged. gitleaks runs in CI and as a pre-commit hook.

## Rotating the listen-only key

1. Regenerate the secondary key of the policy `sfm-consumer-listen` (Azure portal or `az iot hub policy renew-key --renew-key secondary`).
2. Update the repository secret `SFM_EVENTHUB_CONNECTION` with the secondary connection string (Terraform reads it on the next apply).
3. Dispatch the `replay` workflow and confirm the consumer reads messages.
4. Regenerate the primary key, so the old value no longer works.
5. Record the rotation in the incident log.

## Access matrix (Unity Catalog, per environment schema)

| Role | Principal | Schema | Volumes | Tables | Models |
|---|---|---|---|---|---|
| Pipeline writer | automation service principal (or the owner's token where the free workspace has no service principal) | use | read, write | create, modify, select | none |
| Model publisher | the same identity | use | none | select | create, set aliases |
| Analyst reader | `account users` | use | none | select | none |

Tables and the schema carry tags: `source`, `layer`, `contains_personal_data = false`. Lineage from bronze to gold is visible in Unity Catalog. `sfm_test` and `sfm_prod` are created by Terraform; `sfm_dev` is for development only.

## Scanning in CI

- gitleaks: secrets in the repository history (the sample plant's planted secrets are excluded by path).
- checkov: Terraform; each skipped check and its reason is in `infra/.checkov.yml`.
- Trivy: the repository, the Helm chart and the container image.
- syft: an SBOM for each image build, attached to the run.
- The cost guard: policy as code on every Terraform plan.

## Privacy

There is no personal data in the project. The hygiene scan checks every public file for e-mail addresses and phone numbers. The assistant does not store questions; visitors are rate-limited by a salted hash that never leaves memory.

## The site and the API

- The site is static; it calls the API only for the assistant, the audit of the sample plant and image uploads.
- The API accepts calls from the site's origin only (CORS), limits requests per visitor and per day, limits uploads to 2 MB images, and returns plain text.
