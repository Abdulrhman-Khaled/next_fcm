import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

USER_CUSTOM_FIELDS = {
	"User": [
		{
			"fieldname": "fcm_section",
			"label": "FCM Notifications",
			"fieldtype": "Section Break",
			"insert_after": "api_access",
			"collapsible": 1,
		},
		{
			"fieldname": "fcm_enabled",
			"label": "Enable FCM Notifications",
			"fieldtype": "Check",
			"default": "1",
			"insert_after": "fcm_section",
		},
		{
			"fieldname": "fcm_language",
			"label": "Preferred FCM Language",
			"fieldtype": "Select",
			"options": "\nen\nar",
			"insert_after": "fcm_enabled",
		},
		{
			"fieldname": "fcm_platform",
			"label": "Last Active FCM Platform",
			"fieldtype": "Data",
			"read_only": 1,
			"insert_after": "fcm_language",
		},
		{
			"fieldname": "fcm_column_break",
			"fieldtype": "Column Break",
			"insert_after": "fcm_platform",
		},
		{
			"fieldname": "fcm_device_token",
			"label": "FCM Device Token",
			"fieldtype": "Small Text",
			"insert_after": "fcm_column_break",
			"description": "Synced automatically with the user's latest active FCM Device.",
		},
		{
			"fieldname": "fcm_last_token_updated",
			"label": "Last FCM Token Update",
			"fieldtype": "Datetime",
			"read_only": 1,
			"insert_after": "fcm_device_token",
		},
	]
}


def setup_user_custom_fields():
	"""Create or update FCM custom fields on the User DocType."""
	create_custom_fields(USER_CUSTOM_FIELDS, update=True)


def after_install():
	setup_user_custom_fields()


def after_migrate():
	setup_user_custom_fields()


def before_uninstall():
	for field in USER_CUSTOM_FIELDS["User"]:
		custom_field_name = frappe.db.get_value(
			"Custom Field",
			{"dt": "User", "fieldname": field["fieldname"]},
			"name",
		)
		if custom_field_name:
			frappe.delete_doc("Custom Field", custom_field_name, ignore_missing=True)
