import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime, now_datetime

from next_fcm.services.firebase_client import get_fcm_settings, resolve_fcm_app_name
from next_fcm.services.recipient_resolver import resolve_notification_devices
from next_fcm.tasks.scheduler import compute_next_run


class FCMNotification(Document):
	def validate(self):
		if not self.fcm_app:
			self.fcm_app = resolve_fcm_app_name()

		if self.notification_type == "Push Notification":
			has_en = bool((self.title_en or "").strip() or (self.body_en or "").strip())
			has_ar = bool((self.title_ar or "").strip() or (self.body_ar or "").strip())
			if not has_en and not has_ar:
				frappe.throw(_("Please provide at least English or Arabic notification title/body."))

		if self.target_mode == "Audience List" and not self.targets:
			frappe.throw(_("Please add at least one target row when Target Mode is Audience List."))

		self._validate_broadcast_route_policy()

		if self.target_mode == "Topic" and self.topic:
			topic_app = frappe.db.get_value("FCM Topic", self.topic, "fcm_app")
			if topic_app and topic_app != self.fcm_app:
				frappe.throw(_("Selected FCM Topic belongs to {0}, not {1}.").format(topic_app, self.fcm_app))

		if self.extra_data:
			try:
				parsed = json.loads(self.extra_data)
				if not isinstance(parsed, dict):
					frappe.throw(_("Extra Data must be a JSON object."))
			except json.JSONDecodeError as exc:
				frappe.throw(_("Invalid Extra Data JSON: {0}").format(str(exc)))

		if self.schedule_type == "Scheduled Once":
			if not self.scheduled_datetime:
				frappe.throw(_("Scheduled Date & Time is required."))
		elif self.schedule_type == "Recurring":
			compute_next_run(self)

	def _validate_broadcast_route_policy(self):
		if (
			self.target_mode not in ("All Active Devices", "Topic")
			or self.action_type != "DocType Record"
			or not self.route_doctype
		):
			return

		app_doc = frappe.get_cached_doc("FCM App", self.fcm_app)
		policy = app_doc.get("broadcast_route_policy") or "Allow All DocTypes"
		if policy == "Allow All DocTypes":
			return

		listed = {
			row.document_type
			for row in (app_doc.get("broadcast_policy_doctypes") or [])
			if row.document_type
		}

		if policy == "Block Listed DocTypes" and self.route_doctype in listed:
			frappe.throw(
				_(
					"FCM App {0} blocks broadcasting {1} records to {2}. Use Target Mode = 'Audience List' to target only the authorized recipient."
				).format(self.fcm_app, self.route_doctype, self.target_mode)
			)

		if policy == "Allow Only Listed DocTypes" and self.route_doctype not in listed:
			allowed_label = ", ".join(sorted(listed)) if listed else _("None")
			frappe.throw(
				_(
					"FCM App {0} only allows broadcasting DocType Records for: {1}. To route to {2}, use Target Mode = 'Audience List'."
				).format(self.fcm_app, allowed_label, self.route_doctype)
			)

	def on_submit(self):
		if self.schedule_type == "Send Immediately":
			self.db_set("status", "Queued", update_modified=False)
			frappe.enqueue(
				"next_fcm.services.sender.dispatch_fcm_notification",
				queue="default",
				enqueue_after_commit=True,
				notification_name=self.name,
			)
		elif self.schedule_type == "Scheduled Once":
			if get_datetime(self.scheduled_datetime) <= now_datetime():
				self.db_set("status", "Queued", update_modified=False)
				frappe.enqueue(
					"next_fcm.services.sender.dispatch_fcm_notification",
					queue="default",
					enqueue_after_commit=True,
					notification_name=self.name,
				)
			else:
				self.db_set(
					{"status": "Scheduled", "next_run_at": self.scheduled_datetime},
					update_modified=False,
				)
		elif self.schedule_type == "Recurring":
			next_dt = compute_next_run(self)
			self.db_set(
				{
					"status": "Active Recurring" if next_dt else "Sent",
					"next_run_at": next_dt,
				},
				update_modified=False,
			)

	def on_cancel(self):
		self.db_set({"status": "Cancelled", "next_run_at": None}, update_modified=False)


@frappe.whitelist()
def preview_audience(notification_name: str):
	"""Return a count breakdown of active devices matched by an FCM Notification."""
	frappe.only_for("System Manager")
	doc = frappe.get_doc("FCM Notification", notification_name)
	if doc.target_mode == "Topic":
		topic_fb = frappe.db.get_value("FCM Topic", doc.topic, "firebase_topic_name")
		return {"mode": "Topic", "topic": topic_fb}

	settings = get_fcm_settings()
	devices = resolve_notification_devices(doc, default_language=settings.default_language or "en")
	ar_count = sum(1 for d in devices if d.get("effective_language") == "ar")
	en_count = len(devices) - ar_count
	return {
		"mode": doc.target_mode,
		"total": len(devices),
		"ar_count": ar_count,
		"en_count": en_count,
	}


@frappe.whitelist()
def resend_notification(notification_name: str):
	"""Manually re-enqueue a submitted FCM Notification immediately."""
	frappe.only_for("System Manager")
	doc = frappe.get_doc("FCM Notification", notification_name)
	if doc.docstatus != 1:
		frappe.throw(_("Only submitted notifications can be resent."))

	frappe.enqueue(
		"next_fcm.services.sender.dispatch_fcm_notification",
		queue="default",
		enqueue_after_commit=True,
		notification_name=doc.name,
	)
	return {"status": "queued", "notification": doc.name}


@frappe.whitelist()
def toggle_pause_recurring(notification_name: str, pause: int | str = 1):
	"""Pause or resume a submitted Recurring FCM Notification."""
	frappe.only_for("System Manager")
	doc = frappe.get_doc("FCM Notification", notification_name)
	if doc.docstatus != 1 or doc.schedule_type != "Recurring":
		frappe.throw(_("Only submitted Recurring notifications can be paused or resumed."))

	if int(pause):
		doc.db_set({"status": "Paused", "next_run_at": None}, update_modified=False)
		return {"status": "Paused"}

	next_dt = compute_next_run(doc)
	doc.db_set(
		{"status": "Active Recurring" if next_dt else "Sent", "next_run_at": next_dt},
		update_modified=False,
	)
	return {"status": "Active Recurring" if next_dt else "Sent", "next_run_at": next_dt}
