import hashlib

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime


def compute_token_hash(token: str) -> str:
	return hashlib.sha256((token or "").strip().encode("utf-8")).hexdigest()


class FCMDevice(Document):
	def validate(self):
		self.fcm_token = (self.fcm_token or "").strip()
		if not self.fcm_token:
			frappe.throw(_("FCM Token is required."))

		self.token_hash = compute_token_hash(self.fcm_token)

		if (self.reference_doctype and not self.reference_name) or (
			self.reference_name and not self.reference_doctype
		):
			frappe.throw(_("Both Reference DocType and Reference Name must be provided together."))

		if self.reference_doctype and self.reference_name:
			if not frappe.db.exists(self.reference_doctype, self.reference_name):
				frappe.throw(
					_("{0} {1} does not exist.").format(self.reference_doctype, self.reference_name)
				)

		if not self.last_seen:
			self.last_seen = now_datetime()

	def on_update(self):
		self._sync_user_fields()

	def on_trash(self):
		if self.user and self.user != "Guest":
			self._refresh_user_after_deactivate(self.user, removed_token=self.fcm_token)

	def _sync_user_fields(self):
		if not self.user or self.user == "Guest":
			return
		if not frappe.db.has_column("User", "fcm_device_token"):
			return

		if self.is_active:
			frappe.db.set_value(
				"User",
				self.user,
				{
					"fcm_device_token": self.fcm_token,
					"fcm_platform": self.platform,
					"fcm_last_token_updated": self.last_seen or now_datetime(),
				},
				update_modified=False,
			)
		else:
			self._refresh_user_after_deactivate(self.user, removed_token=self.fcm_token)

	def _refresh_user_after_deactivate(self, user: str, removed_token: str):
		current_token = frappe.db.get_value("User", user, "fcm_device_token")
		if current_token != removed_token:
			return

		fallback = frappe.db.get_value(
			"FCM Device",
			{"user": user, "is_active": 1, "name": ["!=", self.name]},
			["fcm_token", "platform", "last_seen"],
			order_by="last_seen desc, modified desc",
			as_dict=True,
		)
		if fallback:
			frappe.db.set_value(
				"User",
				user,
				{
					"fcm_device_token": fallback.fcm_token,
					"fcm_platform": fallback.platform,
					"fcm_last_token_updated": fallback.last_seen,
				},
				update_modified=False,
			)
		else:
			frappe.db.set_value(
				"User",
				user,
				{
					"fcm_device_token": None,
					"fcm_platform": None,
				},
				update_modified=False,
			)
