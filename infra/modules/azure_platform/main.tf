# Azure resources for one environment: resource group, App Service plan (F1), Linux web app
# with a system-assigned managed identity, and the IoT hub (Free tier) with a listen-only
# policy and a consumer group. Only these resource types and SKUs pass the cost guard.

terraform {
  required_version = ">= 1.9"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.10" }
  }
}

variable "name" {
  description = "Base name, for example shopfloor-mlops."
  type        = string
}

variable "location" {
  type    = string
  default = "westeurope"
}

variable "create_iot_hub" {
  description = "Only one Free-tier hub is allowed per subscription, so only prod creates it."
  type        = bool
  default     = false
}

variable "web_app_settings" {
  description = "Non-secret app settings for the API."
  type        = map(string)
  default     = {}
}

variable "allowed_origin" {
  type    = string
  default = "https://eigenreza.github.io"
}

variable "tags" {
  type    = map(string)
  default = {}
}

resource "azurerm_resource_group" "this" {
  name     = "${var.name}-rg"
  location = var.location
  tags     = var.tags
}

resource "azurerm_service_plan" "api" {
  name                = "${var.name}-plan"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  os_type             = "Linux"
  sku_name            = "F1"
  tags                = var.tags
}

resource "azurerm_linux_web_app" "api" {
  name                = var.name
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  service_plan_id     = azurerm_service_plan.api.id
  https_only          = true
  tags                = var.tags

  identity {
    type = "SystemAssigned"
  }

  site_config {
    always_on                         = false # not available on F1
    ftps_state                        = "Disabled"
    http2_enabled                     = true
    minimum_tls_version               = "1.2"
    health_check_path                 = "/health"
    health_check_eviction_time_in_min = 10
    app_command_line                  = "gunicorn -k uvicorn.workers.UvicornWorker -w 1 -b 0.0.0.0:8000 sfm.api.main:app"

    application_stack {
      python_version = "3.11"
    }

    cors {
      allowed_origins = [var.allowed_origin]
    }
  }

  logs {
    detailed_error_messages = true
    failed_request_tracing  = true
    http_logs {
      file_system {
        retention_in_days = 7
        retention_in_mb   = 35
      }
    }
  }

  app_settings = merge({
    SCM_DO_BUILD_DURING_DEPLOYMENT = "true"
    WEBSITES_PORT                  = "8000"
  }, var.web_app_settings)

  # keys set by the operator outside code (never kept in state or in the repository)
  lifecycle {
    ignore_changes = [app_settings["LLM_API_KEY"], app_settings["SFM_SERVING_URL"], app_settings["SFM_SERVING_TOKEN"]]
  }
}

resource "azurerm_iothub" "hub" {
  count               = var.create_iot_hub ? 1 : 0
  name                = "${var.name}-hub"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  tags                = var.tags

  sku {
    name     = "F1"
    capacity = 1
  }

  event_hub_partition_count    = 2
  event_hub_retention_in_days  = 1    # the most the Free tier allows
  local_authentication_enabled = true # the built-in Event Hubs-compatible endpoint needs a key
}

resource "azurerm_iothub_shared_access_policy" "listen" {
  count               = var.create_iot_hub ? 1 : 0
  name                = "sfm-consumer-listen"
  resource_group_name = azurerm_resource_group.this.name
  iothub_name         = azurerm_iothub.hub[0].name
  service_connect     = true # read device-to-cloud messages only
}

resource "azurerm_iothub_consumer_group" "consumer" {
  count                  = var.create_iot_hub ? 1 : 0
  name                   = "sfm-consumer"
  iothub_name            = azurerm_iothub.hub[0].name
  eventhub_endpoint_name = "events"
  resource_group_name    = azurerm_resource_group.this.name
}

# The API reads device twins through Microsoft Entra ID with its managed identity.
resource "azurerm_role_assignment" "api_reads_twins" {
  count                = var.create_iot_hub ? 1 : 0
  scope                = azurerm_iothub.hub[0].id
  role_definition_name = "IoT Hub Data Reader"
  principal_id         = azurerm_linux_web_app.api.identity[0].principal_id
}

output "resource_group" {
  value = azurerm_resource_group.this.name
}

output "web_app_name" {
  value = azurerm_linux_web_app.api.name
}

output "web_app_hostname" {
  value = azurerm_linux_web_app.api.default_hostname
}

output "web_app_principal_id" {
  value = azurerm_linux_web_app.api.identity[0].principal_id
}

output "iot_hub_id" {
  value = var.create_iot_hub ? azurerm_iothub.hub[0].id : null
}

output "iot_hub_hostname" {
  value = var.create_iot_hub ? azurerm_iothub.hub[0].hostname : null
}

output "eventhub_listen_connection" {
  description = "Event Hubs-compatible endpoint connection string with the listen-only key."
  sensitive   = true
  value = var.create_iot_hub ? join("", [
    "Endpoint=${azurerm_iothub.hub[0].event_hub_events_endpoint};",
    "SharedAccessKeyName=${azurerm_iothub_shared_access_policy.listen[0].name};",
    "SharedAccessKey=${azurerm_iothub_shared_access_policy.listen[0].primary_key};",
    "EntityPath=${azurerm_iothub.hub[0].event_hub_events_path}",
  ]) : null
}
