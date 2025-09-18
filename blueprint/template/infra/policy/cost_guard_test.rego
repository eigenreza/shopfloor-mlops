package main

import rego.v1

plan(changes) := {"resource_changes": changes}

rc(address, type, after) := {
	"address": address,
	"type": type,
	"change": {"actions": ["create"], "after": after},
}

f1_plan := rc("module.azure.azurerm_service_plan.api", "azurerm_service_plan", {"sku_name": "F1", "os_type": "Linux"})

free_hub := rc("module.azure.azurerm_iothub.hub[0]", "azurerm_iothub", {"sku": [{"name": "F1", "capacity": 1}]})

test_f1_plan_passes if {
	count(deny) == 0 with input as plan([
		rc("module.azure.azurerm_resource_group.this", "azurerm_resource_group", {}),
		f1_plan,
		rc("module.azure.azurerm_linux_web_app.api", "azurerm_linux_web_app", {}),
		free_hub,
		rc("module.azure.azurerm_role_assignment.api_reads_twins[0]", "azurerm_role_assignment", {}),
	])
}

test_s1_plan_fails if {
	some msg in deny with input as plan([rc("p", "azurerm_service_plan", {"sku_name": "S1"})])
	contains(msg, "is not F1")
}

test_key_vault_fails if {
	some msg in deny with input as plan([rc("kv", "azurerm_key_vault", {"sku_name": "standard"})])
	contains(msg, "azurerm_key_vault")
}

test_storage_account_fails if {
	some msg in deny with input as plan([rc("sa", "azurerm_storage_account", {})])
	contains(msg, "not on the free allowlist")
}

test_aks_fails if {
	some msg in deny with input as plan([rc("aks", "azurerm_kubernetes_cluster", {})])
	contains(msg, "azurerm_kubernetes_cluster")
}

test_paid_hub_sku_fails if {
	some msg in deny with input as plan([rc("h", "azurerm_iothub", {"sku": [{"name": "S1", "capacity": 1}]})])
	contains(msg, "IoT hub SKU S1")
}

test_two_hub_units_fail if {
	some msg in deny with input as plan([rc("h", "azurerm_iothub", {"sku": [{"name": "F1", "capacity": 2}]})])
	contains(msg, "exactly one unit")
}

test_deleting_a_disallowed_resource_is_fine if {
	count(deny) == 0 with input as plan([{
		"address": "old",
		"type": "azurerm_storage_account",
		"change": {"actions": ["delete"], "after": null},
	}])
}

test_non_azure_resources_are_ignored if {
	count(deny) == 0 with input as plan([
		rc("module.databricks.databricks_schema.env", "databricks_schema", {}),
		rc("module.github.github_repository_environment.prod", "github_repository_environment", {}),
	])
}
