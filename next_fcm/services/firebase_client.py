import json
import threading

import frappe
from frappe import _
from frappe.utils.password import get_decrypted_password

REQUIRED_SERVICE_ACCOUNT_KEYS = ("type", "project_id", "private_key", "client_email")

_APP_LOCK = threading.Lock()


def validate_service_account_json(raw_json: str) -> dict:
	"""Parse and validate a Firebase Admin SDK service account JSON string."""
	if not raw_json or not isinstance(raw_json, str):
		frappe.throw(_("Service Account JSON cannot be empty."))

	try:
		data = json.loads(raw_json)
	except json.JSONDecodeError as exc:
		frappe.throw(_("Invalid Firebase Service Account JSON: {0}").format(str(exc)))

	if not isinstance(data, dict):
		frappe.throw(_("Firebase Service Account JSON must be a JSON object."))

	missing = [key for key in REQUIRED_SERVICE_ACCOUNT_KEYS if not data.get(key)]
	if missing:
		frappe.throw(
			_("Firebase Service Account JSON is missing required fields: {0}").format(", ".join(missing))
		)

	if data.get("type") != "service_account":
		frappe.throw(_('Firebase JSON "type" must be "service_account".'))

	return data


def _firebase_instance_name(fcm_app_name: str) -> str:
	return f"next_fcm::{frappe.local.site}::{fcm_app_name}"


def clear_cached_app(fcm_app_name: str) -> None:
	"""Remove a cached firebase_admin app instance so new credentials are picked up."""
	try:
		import firebase_admin
	except ImportError:
		return

	instance_name = _firebase_instance_name(fcm_app_name)
	with _APP_LOCK:
		try:
			app = firebase_admin.get_app(instance_name)
			firebase_admin.delete_app(app)
		except ValueError:
			pass


def get_fcm_settings():
	"""Return cached FCM Settings single document."""
	return frappe.get_cached_doc("FCM Settings")


def resolve_fcm_app_name(fcm_app_name: str | None = None) -> str:
	"""Resolve explicit FCM App name or fall back to FCM Settings.default_fcm_app."""
	if fcm_app_name:
		if not frappe.db.exists("FCM App", fcm_app_name):
			frappe.throw(_("FCM App {0} does not exist.").format(fcm_app_name))
		return fcm_app_name

	settings = get_fcm_settings()
	if settings.default_fcm_app:
		return settings.default_fcm_app

	default_app = frappe.db.get_value("FCM App", {"is_default": 1, "enabled": 1}, "name")
	if default_app:
		return default_app

	first_enabled = frappe.db.get_value("FCM App", {"enabled": 1}, "name")
	if first_enabled:
		return first_enabled

	frappe.throw(_("No enabled FCM App is configured. Please create an FCM App in Next FCM."))


def get_firebase_app(fcm_app_name: str | None = None, force_reload: bool = False):
	"""Return an initialized firebase_admin.App for the given FCM App."""
	try:
		import firebase_admin
		from firebase_admin import credentials
	except ImportError:
		frappe.throw(
			_("Python package 'firebase-admin' is not installed. Run 'bench setup requirements' in your bench.")
		)

	resolved_name = resolve_fcm_app_name(fcm_app_name)
	app_doc = frappe.get_cached_doc("FCM App", resolved_name)
	if not app_doc.enabled:
		frappe.throw(_("FCM App {0} is disabled.").format(resolved_name))

	if force_reload:
		clear_cached_app(resolved_name)

	instance_name = _firebase_instance_name(resolved_name)
	with _APP_LOCK:
		try:
			return firebase_admin.get_app(instance_name)
		except ValueError:
			raw_json = get_decrypted_password("FCM App", resolved_name, "service_account_json", raise_exception=False)
			if not raw_json:
				frappe.throw(
					_("Firebase Service Account JSON is not configured on FCM App {0}.").format(resolved_name)
				)
			cred_dict = validate_service_account_json(raw_json)
			cred = credentials.Certificate(cred_dict)
			options = {}
			project_id = (app_doc.firebase_project_id or cred_dict.get("project_id") or "").strip()
			if project_id:
				options["projectId"] = project_id
			return firebase_admin.initialize_app(cred, options=options or None, name=instance_name)
