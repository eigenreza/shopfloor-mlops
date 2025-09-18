# Cost guard: fails any Terraform plan that would create or change an Azure resource
# outside the free allowlist. Runs on the plan JSON (`terraform show -json plan`) in CI and
# before every apply.
#
# Allowed in Azure: resource group, App Service plan with SKU F1, Linux web app, IoT hub with
# SKU F1 and one unit (plus its listen policy and consumer group), role assignments, and the
# Entra application, service principal and federated credentials (azuread, no cost).

package main

import rego.v1

allowed_types := {
	"azurerm_resource_group",
	"azurerm_service_plan",
	"azurerm_linux_web_app",
	"azurerm_iothub",
	"azurerm_iothub_shared_access_policy",
	"azurerm_iothub_consumer_group",
	"azurerm_role_assignment",
	"azuread_application",
	"azuread_service_principal",
	"azuread_application_federated_identity_credential",
}

creating_or_updating(rc) if {
	some action in rc.change.actions
	action in {"create", "update"}
}

azure_resource(rc) if startswith(rc.type, "azurerm_")

azure_resource(rc) if startswith(rc.type, "azuread_")

deny contains msg if {
	some rc in input.resource_changes
	azure_resource(rc)
	creating_or_updating(rc)
	not rc.type in allowed_types
	msg := sprintf("%s: resource type %s is not on the free allowlist", [rc.address, rc.type])
}

deny contains msg if {
	some rc in input.resource_changes
	rc.type == "azurerm_service_plan"
	creating_or_updating(rc)
	rc.change.after.sku_name != "F1"
	msg := sprintf("%s: App Service plan SKU %s is not F1", [rc.address, rc.change.after.sku_name])
}

deny contains msg if {
	some rc in input.resource_changes
	rc.type == "azurerm_iothub"
	creating_or_updating(rc)
	some sku in rc.change.after.sku
	sku.name != "F1"
	msg := sprintf("%s: IoT hub SKU %s is not F1", [rc.address, sku.name])
}

deny contains msg if {
	some rc in input.resource_changes
	rc.type == "azurerm_iothub"
	creating_or_updating(rc)
	some sku in rc.change.after.sku
	sku.capacity != 1
	msg := sprintf("%s: IoT hub must have exactly one unit, has %v", [rc.address, sku.capacity])
}

deny contains msg if {
	count([rc |
		some rc in input.resource_changes
		rc.type == "azurerm_iothub"
		"create" in rc.change.actions
	]) > 1
	msg := "only one Free-tier IoT hub is allowed per subscription"
}
