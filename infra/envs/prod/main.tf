# prod: Azure (resource group, API on App Service F1, IoT hub Free), Unity Catalog schema
# sfm_prod with volumes and grants, and the GitHub environments and settings.
#
# State is local to the operator's machine and never committed. Azure access uses the
# operator's own `az login` session, so no Azure secret is stored anywhere.

terraform {
  required_version = ">= 1.9"
  # Local state on the operator's machine (never committed; *.tfstate is ignored).
  backend "local" {}
  required_providers {
    azurerm    = { source = "hashicorp/azurerm", version = "~> 4.10" }
    databricks = { source = "databricks/databricks", version = "~> 1.60" }
    github     = { source = "integrations/github", version = "~> 6.4" }
  }
}

variable "subscription_id" {
  type = string
}

variable "location" {
  type    = string
  default = "westeurope"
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

variable "github_token" {
  description = "Fine-grained token limited to this one repository."
  type        = string
  sensitive   = true
}

variable "github_owner" {
  type    = string
  default = "eigenreza"
}

variable "github_repository" {
  type    = string
  default = "shopfloor-mlops"
}

variable "prod_reviewer_ids" {
  type = list(number)
}

variable "automation_principal_id" {
  description = "Object id of the automation service principal from the bootstrap."
  type        = string
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
}

provider "databricks" {
  host  = var.databricks_host
  token = var.databricks_token
}

provider "github" {
  owner = var.github_owner
  token = var.github_token
}

locals {
  tags = {
    project     = "shopfloor-mlops"
    environment = "prod"
    managed_by  = "terraform"
  }
}

module "azure" {
  source         = "../../modules/azure_platform"
  name           = "shopfloor-mlops"
  location       = var.location
  create_iot_hub = true
  tags           = local.tags
  web_app_settings = {
    SFM_ENVIRONMENT     = "prod"
    SFM_IOTHUB_HOSTNAME = "shopfloor-mlops-hub.azure-devices.net"
    SFM_ALLOWED_ORIGIN  = "https://eigenreza.github.io"
  }
}

# GitHub Actions registers short-lived device certificates on the hub through Entra ID.
resource "azurerm_role_assignment" "automation_registry" {
  scope                = module.azure.iot_hub_id
  role_definition_name = "IoT Hub Registry Contributor"
  principal_id         = var.automation_principal_id
}

module "databricks" {
  source          = "../../modules/databricks_env"
  environment     = "prod"
  pipeline_writer = var.databricks_pipeline_principal
  model_publisher = var.databricks_pipeline_principal
}

module "github" {
  source            = "../../modules/github_repo"
  repository        = var.github_repository
  prod_reviewer_ids = var.prod_reviewer_ids
  variables = {
    SFM_API_URL              = "https://${module.azure.web_app_hostname}"
    SFM_IOTHUB_HOSTNAME      = module.azure.iot_hub_hostname
    SFM_RAW_VOLUME_PROD      = module.databricks.raw_volume_path
    SFM_AZURE_RESOURCE_GROUP = module.azure.resource_group
  }
  secrets = {
    SFM_EVENTHUB_CONNECTION = module.azure.eventhub_listen_connection
  }
}

output "api_hostname" {
  value = module.azure.web_app_hostname
}

output "iot_hub_hostname" {
  value = module.azure.iot_hub_hostname
}
