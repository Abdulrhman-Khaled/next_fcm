import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime
from frappe.utils.password import get_decrypted_password

from next_fcm.services.firebase_client import (
	clear_cached_app,
	get_firebase_app,
	validate_service_account_json,
)


def _is_masked_password(value: str | None) -> bool:
	return bool(value) and set(value) == {"*"}


class FCMApp(Document):
	def validate(self):
		self.firebase_project_id = (self.firebase_project_id or "").strip()
		self._import_service_account_from_file()
		self._validate_inline_json()
		self._update_credentials_status()

	def on_update(self):
		clear_cached_app(self.name)
		self._sync_default_flag()

	def on_trash(self):
		clear_cached_app(self.name)

	def _import_service_account_from_file(self):
		if not self.service_account_json_file:
			return

		file_changed = self.is_new() or self.has_value_changed("service_account_json_file")
		existing_password = None if self.is_new() else get_decrypted_password(
			"FCM App", self.name, "service_account_json", raise_exception=False
		)
		if not file_changed and existing_password:
			return

		file_name = frappe.db.get_value("File", {"file_url": self.service_account_json_file}, "name")
		if not file_name:
			frappe.throw(_("Uploaded Service Account JSON file could not be found."))

		file_doc = frappe.get_doc("File", file_name)
		if not file_doc.is_private:
			file_doc.is_private = 1
			file_doc.save(ignore_permissions=True)
			self.service_account_json_file = file_doc.file_url

		content = file_doc.get_content()
		if isinstance(content, bytes):
			content = content.decode("utf-8")

		cred_dict = validate_service_account_json(content)
		self.service_account_json = json.dumps(cred_dict)
		self._sync_project_id(cred_dict["project_id"])

	def _validate_inline_json(self):
		if not self.service_account_json or _is_masked_password(self.service_account_json):
			return

		cred_dict = validate_service_account_json(self.service_account_json)
		self.service_account_json = json.dumps(cred_dict)
		self._sync_project_id(cred_dict["project_id"])

	def _sync_project_id(self, json_project_id: str):
		expected = (json_project_id or "").strip()
		if not self.firebase_project_id:
			self.firebase_project_id = expected
		elif self.firebase_project_id != expected:
			frappe.throw(
				_("FCM App Firebase Project ID ({0}) does not match Service Account JSON project_id ({1}).").format(
					self.firebase_project_id, expected
				)
			)

	def _update_credentials_status(self):
		has_inline = bool(self.service_account_json) and not _is_masked_password(self.service_account_json)
		has_saved = False
		if not self.is_new():
			has_saved = bool(
				get_decrypted_password("FCM App", self.name, "service_account_json", raise_exception=False)
			)
		self.credentials_status = "Configured" if (has_inline or has_saved) else "Not Configured"

	def _sync_default_flag(self):
		if not self.is_default:
			return

		other_defaults = frappe.get_all(
			"FCM App",
			filters={"is_default": 1, "name": ["!=", self.name]},
			pluck="name",
		)
		for other in other_defaults:
			frappe.db.set_value("FCM App", other, "is_default", 0, update_modified=False)

		if frappe.db.exists("DocType", "FCM Settings"):
			frappe.db.set_single_value("FCM Settings", "default_fcm_app", self.name)


@frappe.whitelist()
def test_connection(fcm_app: str, test_token: str | None = None, dry_run: int | str = 1):
	"""Verify Firebase credentials for an FCM App and optionally send a test notification."""
	frappe.only_for("System Manager")
	app_doc = frappe.get_doc("FCM App", fcm_app)
	firebase_app = get_firebase_app(app_doc.name, force_reload=True)

	frappe.db.set_value("FCM App", app_doc.name, "last_verified_at", now_datetime(), update_modified=False)

	result = {
		"status": "success",
		"fcm_app": app_doc.name,
		"project_id": app_doc.firebase_project_id,
		"message": _("Firebase Admin credentials verified successfully."),
	}

	if test_token:
		from firebase_admin import messaging

		message = messaging.Message(
			notification=messaging.Notification(
				title="Next FCM Connection Test",
				body=f"Verified connection for {app_doc.name}",
			),
			data={"action_type": "None", "click_action": "FLUTTER_NOTIFICATION_CLICK"},
			token=test_token.strip(),
		)
		message_id = messaging.send(message, dry_run=bool(int(dry_run)), app=firebase_app)
		result["message_id"] = message_id
		result["dry_run"] = bool(int(dry_run))
		result["message"] = _("Test notification validated/sent successfully (ID: {0}).").format(message_id)

	return result
