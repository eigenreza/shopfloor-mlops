# Pattern only: a Key Vault for secrets that cannot use federated credentials. The cost guard
# rejects azurerm_key_vault, so this module stays disabled (enable_key_vault = false) unless the
# plant's subscription allows paid resources and the guard's allowlist is changed on purpose.

terraform {
  required_version = ">= 1.9"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.10" }
  }
}

variable "enable_key_vault" {
  type    = bool
  default = false
}

variable "name" {
  type = string
}

variable "resource_group_name" {
  type = string
}

variable "location" {
  type = string
}

variable "tenant_id" {
  type = string
}

resource "azurerm_key_vault" "this" {
  count                         = var.enable_key_vault ? 1 : 0
  name                          = "${var.name}-kv"
  location                      = var.location
  resource_group_name           = var.resource_group_name
  tenant_id                     = var.tenant_id
  sku_name                      = "standard"
  purge_protection_enabled      = true
  soft_delete_retention_days    = 30
  public_network_access_enabled = false
  rbac_authorization_enabled    = true
}
