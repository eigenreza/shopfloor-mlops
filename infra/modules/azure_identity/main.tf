# Entra application and service principal used by automation, with federated credentials
# (OIDC) for GitHub Actions. No client secret is ever created.

terraform {
  required_version = ">= 1.9"
  required_providers {
    azuread = { source = "hashicorp/azuread", version = "~> 3.0" }
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.10" }
  }
}

variable "display_name" {
  type = string
}

variable "github_repository" {
  description = "owner/name"
  type        = string
}

variable "github_subject_prefix" {
  description = "OIDC subject prefix GitHub presents, for example repo:owner@id/name@id when the repository uses immutable subjects. Empty means repo:owner/name."
  type        = string
  default     = ""
}

locals {
  subject_prefix = var.github_subject_prefix != "" ? var.github_subject_prefix : "repo:${var.github_repository}"
}

variable "github_environments" {
  type    = list(string)
  default = ["test", "prod"]
}

variable "subscription_id" {
  type = string
}

resource "azuread_application" "automation" {
  display_name = var.display_name
}

resource "azuread_service_principal" "automation" {
  client_id = azuread_application.automation.client_id
}

resource "azuread_application_federated_identity_credential" "github_env" {
  for_each       = toset(var.github_environments)
  application_id = azuread_application.automation.id
  display_name   = "github-${each.value}"
  issuer         = "https://token.actions.githubusercontent.com"
  audiences      = ["api://AzureADTokenExchange"]
  subject        = "${local.subject_prefix}:environment:${each.value}"
}

resource "azuread_application_federated_identity_credential" "github_main" {
  application_id = azuread_application.automation.id
  display_name   = "github-main"
  issuer         = "https://token.actions.githubusercontent.com"
  audiences      = ["api://AzureADTokenExchange"]
  subject        = "${local.subject_prefix}:ref:refs/heads/main"
}

locals {
  # Role definition ids the automation identity may assign: IoT Hub Data Reader and
  # IoT Hub Registry Contributor.
  assignable_roles = "b447c946-2db7-41ec-983d-d8bf3b1c77e3, 4ea46cd5-c1b2-4a8e-910b-273211f9ce47"
}

resource "azurerm_role_assignment" "contributor" {
  scope                = "/subscriptions/${var.subscription_id}"
  role_definition_name = "Contributor"
  principal_id         = azuread_service_principal.automation.object_id
}

# May create and delete role assignments, but only for the two data-plane roles above.
resource "azurerm_role_assignment" "rbac_admin" {
  scope                = "/subscriptions/${var.subscription_id}"
  role_definition_name = "Role Based Access Control Administrator"
  principal_id         = azuread_service_principal.automation.object_id
  condition_version    = "2.0"
  condition = join(" AND ", [
    "((!(ActionMatches{'Microsoft.Authorization/roleAssignments/write'})) OR (@Request[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${local.assignable_roles}}))",
    "((!(ActionMatches{'Microsoft.Authorization/roleAssignments/delete'})) OR (@Resource[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${local.assignable_roles}}))",
  ])
}

output "client_id" {
  value = azuread_application.automation.client_id
}

output "principal_id" {
  value = azuread_service_principal.automation.object_id
}
