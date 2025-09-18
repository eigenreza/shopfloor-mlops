# Pattern only: an AKS cluster for the API and model service. The platform runs the same
# Helm chart on a local kind cluster in CI instead. The cost guard rejects this resource
# type, so `enable_aks` stays false; the module is checked with `terraform validate` only.

terraform {
  required_version = ">= 1.9"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.10" }
  }
}

variable "enable_aks" {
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

resource "azurerm_kubernetes_cluster" "this" {
  count               = var.enable_aks ? 1 : 0
  name                = "${var.name}-aks"
  location            = var.location
  resource_group_name = var.resource_group_name
  dns_prefix          = var.name
  sku_tier            = "Free"

  default_node_pool {
    name       = "system"
    node_count = 1
    vm_size    = "Standard_B2s"
  }

  identity {
    type = "SystemAssigned"
  }

  network_profile {
    network_plugin = "azure"
  }

  oidc_issuer_enabled       = true
  workload_identity_enabled = true
}
