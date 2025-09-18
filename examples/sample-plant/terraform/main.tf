terraform {
  backend "local" {
    path = "terraform.tfstate"
  }
}

provider "azurerm" {
  features {}
}

variable "sql_admin_password" {
  type    = string
  default = "Bottling2024!"
}

variable "client_secret" {
  type    = string
  default = "committed-client-secret-for-the-demo"
}

resource "azurerm_resource_group" "plant" {
  name     = "bottling-plant"
  location = "westeurope"
}

resource "azurerm_storage_account" "lake" {
  name                            = "bottlinglake"
  resource_group_name             = azurerm_resource_group.plant.name
  location                        = azurerm_resource_group.plant.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  public_network_access_enabled   = true
  allow_nested_items_to_be_public = true
  min_tls_version                 = "TLS1_0"
  https_traffic_only_enabled      = false
}

resource "azurerm_mssql_server" "erp" {
  name                          = "bottling-erp"
  resource_group_name           = azurerm_resource_group.plant.name
  location                      = azurerm_resource_group.plant.location
  version                       = "12.0"
  administrator_login           = "sqladmin"
  administrator_login_password  = var.sql_admin_password
  public_network_access_enabled = true
}

resource "azurerm_mssql_firewall_rule" "everyone" {
  name             = "allow-all"
  server_id        = azurerm_mssql_server.erp.id
  start_ip_address = "0.0.0.0"
  end_ip_address   = "255.255.255.255"
}

resource "azurerm_key_vault" "plant" {
  name                       = "bottling-kv"
  location                   = azurerm_resource_group.plant.location
  resource_group_name        = azurerm_resource_group.plant.name
  tenant_id                  = "00000000-0000-0000-0000-000000000000"
  sku_name                   = "standard"
  purge_protection_enabled   = false
  soft_delete_retention_days = 7
}
