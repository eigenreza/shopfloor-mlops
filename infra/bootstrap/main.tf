# One-time local bootstrap, run once by the subscription owner after `az login`.
# Creates the identity that GitHub Actions uses afterwards, so no Azure
# secret is ever stored. State stays on the owner's machine and is never committed.

terraform {
  required_version = ">= 1.9"
  required_providers {
    azuread = { source = "hashicorp/azuread", version = "~> 3.0" }
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.10" }
  }
}

variable "subscription_id" {
  type = string
}

variable "github_repository" {
  type    = string
  default = "eigenreza/shopfloor-mlops"
}

variable "github_subject_prefix" {
  description = "Set from the repository's OIDC setting (actions/oidc/customization/sub, sub_claim_prefix)."
  type        = string
  default     = ""
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
}

provider "azuread" {}

module "identity" {
  source                = "../modules/azure_identity"
  display_name          = "shopfloor-mlops-automation"
  github_repository     = var.github_repository
  github_subject_prefix = var.github_subject_prefix
  subscription_id       = var.subscription_id
}

output "automation_client_id" {
  value = module.identity.client_id
}

output "automation_principal_id" {
  value = module.identity.principal_id
}
