# GitHub settings: deployment environments with protection rules, variables and the one
# repository secret (the IoT hub listen-only connection, used by the scheduled runs).

terraform {
  required_version = ">= 1.9"
  required_providers {
    github = { source = "integrations/github", version = "~> 6.4" }
  }
}

variable "repository" {
  type = string
}

variable "prod_reviewer_ids" {
  description = "GitHub user ids that must approve prod deployments."
  type        = list(number)
}

variable "variables" {
  description = "Repository variables (non-secret)."
  type        = map(string)
  default     = {}
}

variable "secrets" {
  description = "Repository secrets for the scheduled runs, which run on main without an approval step."
  type        = map(string)
  default     = {}
  sensitive   = true
}

resource "github_repository_environment" "test" {
  repository  = var.repository
  environment = "test"
}

resource "github_repository_environment" "prod" {
  repository          = var.repository
  environment         = "prod"
  prevent_self_review = false
  reviewers {
    users = var.prod_reviewer_ids
  }
  deployment_branch_policy {
    protected_branches     = false
    custom_branch_policies = true
  }
}

resource "github_repository_environment_deployment_policy" "prod_main" {
  repository     = var.repository
  environment    = github_repository_environment.prod.environment
  branch_pattern = "main"
}

resource "github_actions_variable" "vars" {
  for_each      = var.variables
  repository    = var.repository
  variable_name = each.key
  value         = each.value
}

resource "github_actions_secret" "repo" {
  for_each        = nonsensitive(toset(keys(var.secrets)))
  repository      = var.repository
  secret_name     = each.value
  plaintext_value = var.secrets[each.value]
}
