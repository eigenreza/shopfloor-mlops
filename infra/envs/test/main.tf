# test: Unity Catalog schema sfm_test with volumes, grants and a secret scope. No Azure
# resources: test uses the local MQTT broker instead of the IoT hub (one free hub per
# subscription is kept for prod).

terraform {
  required_version = ">= 1.9"
  # Local state on the operator's machine (never committed; *.tfstate is ignored).
  backend "local" {}
  required_providers {
    databricks = { source = "databricks/databricks", version = "~> 1.60" }
  }
}

variable "databricks_host" {
  type = string
}

variable "databricks_token" {
  type      = string
  sensitive = true
}

variable "databricks_pipeline_principal" {
  type = string
}

provider "databricks" {
  host  = var.databricks_host
  token = var.databricks_token
}

module "databricks" {
  source          = "../../modules/databricks_env"
  environment     = "test"
  pipeline_writer = var.databricks_pipeline_principal
  model_publisher = var.databricks_pipeline_principal
}

output "schema" {
  value = module.databricks.schema
}
