import json

import frappe
from frappe import _
from frappe.model.document import Document


class FCMLog(Document):
	pass


@frappe.whitelist()
def resend_failed(log_name: str):
	"""Re-send notification only to still-active devices that failed in this log."""
	frappe.only_for("System Manager")
	log_doc = frappe.get_doc("FCM Log", log_name)

	failed_devices = [
		row.fcm_device for row in (log_doc.details or []) if row.status == "Failed" and row.fcm_device
	]
	if not failed_devices:
		frappe.throw(_("No failed devices with a linked FCM Device record found in this log."))

	active_devices = frappe.get_all(
		"FCM Device",
		filters={"name": ["in", failed_devices], "is_active": 1},
		pluck="name",
	)
	if not active_devices:
		frappe.throw(_("All failed devices in this log have since been deactivated."))

	payload = {}
	if log_doc.payload_snapshot:
		try:
			payload = json.loads(log_doc.payload_snapshot)
		except json.JSONDecodeError:
			payload = {}

	from next_fcm.services.sender import enqueue_resend_for_devices

	enqueue_resend_for_devices(
		device_names=active_devices,
		fcm_app=log_doc.fcm_app,
		payload=payload,
		source_type=log_doc.source_type or "Notification",
		fcm_notification=log_doc.fcm_notification,
		fcm_event_rule=log_doc.fcm_event_rule,
		reference_doctype=log_doc.reference_doctype,
		reference_name=log_doc.reference_name,
	)
	return {"status": "queued", "device_count": len(active_devices)}
