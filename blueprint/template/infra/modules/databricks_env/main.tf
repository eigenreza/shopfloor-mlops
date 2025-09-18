# Unity Catalog objects for one environment: schema, volumes, grants, tags and a secret
# scope. Pipelines, scheduled runs, the serving endpoint and model registration belong to the
# Databricks Asset Bundle, not here.

terraform {
  required_version = ">= 1.9"
  required_providers {
    databricks = { source = "databricks/databricks", version = "~> 1.60" }
  }
}

variable "catalog" {
  type    = string
  default = "workspace"
}

variable "environment" {
  type = string
  validation {
    condition     = contains(["dev", "test", "prod"], var.environment)
    error_message = "environment must be dev, test or prod"
  }
}

variable "pipeline_writer" {
  description = "Principal that runs pipelines and scheduled tasks (service principal application id or user name)."
  type        = string
}

variable "model_publisher" {
  type = string
}

variable "analyst_readers" {
  description = "Group with read access to gold tables."
  type        = string
  default     = "account users"
}

locals {
  schema = "sfm_${var.environment}"
}

resource "databricks_schema" "env" {
  catalog_name = var.catalog
  name         = local.schema
  comment      = "shopfloor-mlops ${var.environment}: bronze, silver, gold, features, scores, monitoring"
  properties = {
    contains_personal_data = "false"
    environment            = var.environment
    source                 = "shopfloor-mlops"
  }
}

resource "databricks_volume" "raw" {
  catalog_name = var.catalog
  schema_name  = databricks_schema.env.name
  name         = "raw"
  volume_type  = "MANAGED"
  comment      = "Landing area: telemetry batches, quarantine, historian extracts, checkpoints"
}

resource "databricks_volume" "artifacts" {
  catalog_name = var.catalog
  schema_name  = databricks_schema.env.name
  name         = "artifacts"
  volume_type  = "MANAGED"
  comment      = "Replay file, published snapshots and reports"
}

locals {
  role_privileges = {
    writer    = ["USE_SCHEMA", "CREATE_TABLE", "CREATE_MATERIALIZED_VIEW", "CREATE_FUNCTION", "MODIFY", "SELECT", "READ_VOLUME", "WRITE_VOLUME"]
    publisher = ["USE_SCHEMA", "CREATE_MODEL", "SELECT"]
    reader    = ["USE_SCHEMA", "SELECT"]
  }
  role_principal = {
    writer    = var.pipeline_writer
    publisher = var.model_publisher
    reader    = var.analyst_readers
  }
  # One grant per principal: Unity Catalog merges grants to the same principal, so separate
  # blocks for one principal (as in dev, where one user has two roles) would never settle.
  schema_grants = {
    for p in distinct(values(local.role_principal)) : p => sort(distinct(flatten([
      for role, who in local.role_principal : local.role_privileges[role] if who == p
    ])))
  }
}

resource "databricks_grants" "schema" {
  schema = "${var.catalog}.${databricks_schema.env.name}"
  dynamic "grant" {
    for_each = local.schema_grants
    content {
      principal  = grant.key
      privileges = grant.value
    }
  }
}

resource "databricks_secret_scope" "env" {
  name = "sfm-${var.environment}"
}

resource "databricks_secret_acl" "writer_reads" {
  scope      = databricks_secret_scope.env.name
  principal  = var.pipeline_writer
  permission = "READ"
}

output "schema" {
  value = "${var.catalog}.${databricks_schema.env.name}"
}

output "raw_volume_path" {
  value = "/Volumes/${var.catalog}/${databricks_schema.env.name}/raw"
}

output "artifacts_volume_path" {
  value = "/Volumes/${var.catalog}/${databricks_schema.env.name}/artifacts"
}
