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
	savepoint_name = "next_fcm_user_custom_fields"
	frappe.db.savepoint(savepoint_name)
	try:
		create_custom_fields(USER_CUSTOM_FIELDS, ignore_validate=True, update=True)
	except frappe.ValidationError:
		# Fallback if an unrelated app left a broken DocType Link on User (e.g. missing linked DocType)
		frappe.db.rollback(save_point=savepoint_name)
		_create_custom_fields_bypass_doctype_links(USER_CUSTOM_FIELDS["User"])


def _create_custom_fields_bypass_doctype_links(fields: list[dict]):
	for df in fields:
		field_name = f"User-{df['fieldname']}"
		existing_name = frappe.db.get_value(
			"Custom Field",
			{"dt": "User", "fieldname": df["fieldname"]},
			"name",
		)
		if existing_name:
			doc = frappe.get_doc("Custom Field", existing_name)
			doc.update(df)
			doc.flags.ignore_validate = True
			doc.db_update()
		else:
			doc = frappe.get_doc(
				{
					"doctype": "Custom Field",
					"name": field_name,
					"dt": "User",
					"is_system_generated": 1,
					**df,
				}
			)
			doc.flags.ignore_validate = True
			doc.db_insert()

	frappe.db.updatedb("User")
	frappe.clear_cache(doctype="User")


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
