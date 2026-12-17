import functools
import inspect
import json
import time

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from next_fcm.next_fcm.doctype.fcm_device.fcm_device import compute_token_hash
from next_fcm.services.firebase_client import get_fcm_settings, resolve_fcm_app_name
from next_fcm.services.topic_service import _normalize_topic_list, sync_device_topics

VALID_PLATFORMS = {"Android", "iOS", "Web"}
VALID_LANGUAGES = {"en", "ar"}


def _mask_token(token: str | None) -> str:
	raw = (token or "").strip()
	if not raw:
		return ""
	if len(raw) <= 16:
		return "***"
	return f"{raw[:8]}...{raw[-6:]}"


def _record_api_error_log(endpoint: str, exc: Exception, params: dict, duration_ms: int = 0) -> None:
	"""Persist failed API call diagnostics into FCM Log without masking the original error."""
	try:
		in_test = bool(getattr(frappe.flags, "in_test", False))
		if not in_test:
			frappe.db.rollback()

		requested_app = (params.get("fcm_app") or "").strip()
		valid_app = requested_app if (requested_app and frappe.db.exists("FCM App", requested_app)) else None

		ref_dt = (params.get("reference_doctype") or "").strip()
		ref_name = (params.get("reference_name") or "").strip()
		valid_ref_dt = None
		valid_ref_name = None
		if ref_dt and ref_name and frappe.db.exists("DocType", ref_dt) and frappe.db.exists(ref_dt, ref_name):
			valid_ref_dt = ref_dt
			valid_ref_name = ref_name

		sanitized_params = {}
		for key, val in (params or {}).items():
			if key == "fcm_token":
				sanitized_params[key] = _mask_token(str(val) if val is not None else "")
			else:
				sanitized_params[key] = val

		session_user = getattr(getattr(frappe, "session", None), "user", None) or "Guest"
		snapshot = {
			"endpoint": f"next_fcm.api.v1.{endpoint}",
			"session_user": session_user,
			"params": sanitized_params,
			"error_type": exc.__class__.__name__,
			"error_message": str(exc),
			"traceback": frappe.get_traceback(),
		}

		target_summary = (
			f"API {endpoint} | app={requested_app or '-'} | user={params.get('user') or session_user}"
		)[:140]
		error_summary = f"[{endpoint}] {exc.__class__.__name__}: {exc}"[:500]

		log_doc = frappe.get_doc(
			{
				"doctype": "FCM Log",
				"source_type": "API Call",
				"fcm_app": valid_app,
				"status": "Failed",
				"sent_at": now_datetime(),
				"duration_ms": duration_ms,
				"reference_doctype": valid_ref_dt,
				"reference_name": valid_ref_name,
				"total_targeted": 0,
				"success_count": 0,
				"failure_count": 1,
				"target_summary": target_summary,
				"error_summary": error_summary,
				"payload_snapshot": json.dumps(snapshot, default=str, indent=2),
			}
		)
		log_doc.insert(ignore_permissions=True, ignore_links=True)

		if not in_test:
			frappe.db.commit()
	except Exception:
		pass


def _log_api_errors(endpoint_name: str):
	"""Decorator that logs unhandled exceptions from v1 API endpoints to FCM Log."""

	def decorator(fn):
		sig = inspect.signature(fn)

		@functools.wraps(fn)
		def wrapper(*args, **kwargs):
			started = time.perf_counter()
			try:
				return fn(*args, **kwargs)
			except Exception as exc:
				params = {}
				try:
					bound = sig.bind_partial(*args, **kwargs)
					params = dict(bound.arguments)
				except Exception:
					params = dict(kwargs)
				duration_ms = int((time.perf_counter() - started) * 1000)
				_record_api_error_log(endpoint_name, exc, params, duration_ms=duration_ms)
				raise

		return wrapper

	return decorator


def _resolve_device_language(language: str | None, settings) -> str:
	lang = (language or "").strip().lower()
	if lang in VALID_LANGUAGES:
		return lang
	return settings.default_language or "en"


def _find_existing_device(fcm_app: str, token_hash: str, device_id: str | None = None):
	by_token = frappe.db.get_value("FCM Device", {"token_hash": token_hash}, "name")
	if by_token:
		return frappe.get_doc("FCM Device", by_token), False

	if device_id:
		by_device_id = frappe.db.get_value(
			"FCM Device",
			{"fcm_app": fcm_app, "device_id": device_id},
			"name",
		)
		if by_device_id:
			return frappe.get_doc("FCM Device", by_device_id), False

	return None, True


@frappe.whitelist(allow_guest=True)
@_log_api_errors("register_device")
def register_device(
	fcm_token: str,
	device_id: str | None = None,
	fcm_app: str | None = None,
	platform: str = "Android",
	language: str | None = None,
	device_model: str | None = None,
	os_version: str | None = None,
	app_version: str | None = None,
	app_type: str | None = None,
	reference_doctype: str | None = None,
	reference_name: str | None = None,
	user: str | None = None,
	topics=None,
):
	"""Register or refresh a mobile device FCM token and optional topic subscriptions."""
	token = (fcm_token or "").strip()
	if not token:
		frappe.throw(_("fcm_token is required."), frappe.ValidationError)

	platform = (platform or "Android").strip()
	if platform not in VALID_PLATFORMS:
		frappe.throw(_("platform must be one of: Android, iOS, Web."), frappe.ValidationError)

	settings = get_fcm_settings()
	resolved_app = resolve_fcm_app_name(fcm_app)
	resolved_lang = _resolve_device_language(language, settings)
	session_user = frappe.session.user

	if (reference_doctype and not reference_name) or (reference_name and not reference_doctype):
		frappe.throw(
			_("Both reference_doctype and reference_name must be provided together."),
			frappe.ValidationError,
		)

	if session_user == "Guest" and (reference_doctype or reference_name):
		if not cint(settings.allow_guest_reference_binding):
			frappe.throw(
				_("Guest sessions cannot bind reference_doctype/reference_name unless enabled in FCM Settings."),
				frappe.PermissionError,
			)

	token_hash = compute_token_hash(token)
	device_doc, is_new = _find_existing_device(resolved_app, token_hash, device_id=device_id)

	if is_new:
		device_doc = frappe.new_doc("FCM Device")

	device_doc.fcm_app = resolved_app
	device_doc.fcm_token = token
	device_doc.token_hash = token_hash
	device_doc.is_active = 1
	device_doc.platform = platform
	device_doc.language = resolved_lang
	device_doc.last_seen = now_datetime()
	device_doc.last_error = None

	if device_id:
		device_doc.device_id = device_id.strip()
	if device_model is not None:
		device_doc.device_model = device_model
	if os_version is not None:
		device_doc.os_version = os_version
	if app_version is not None:
		device_doc.app_version = app_version
	if app_type is not None:
		device_doc.app_type = app_type

	if user is not None:
		requested_user = user.strip()
		if requested_user == "":
			device_doc.user = None
		else:
			if session_user == "Guest" and not cint(settings.allow_guest_reference_binding):
				frappe.throw(
					_("Guest sessions cannot bind user unless enabled in FCM Settings."),
					frappe.PermissionError,
				)
			if (
				session_user != "Guest"
				and requested_user != session_user
				and "System Manager" not in frappe.get_roles()
				and not cint(settings.allow_guest_reference_binding)
			):
				frappe.throw(
					_("Not permitted to bind device to another user."),
					frappe.PermissionError,
				)
			if not frappe.db.exists("User", requested_user):
				frappe.throw(_("User {0} does not exist.").format(requested_user), frappe.ValidationError)
			device_doc.user = requested_user
	elif session_user != "Guest":
		device_doc.user = session_user
	elif is_new:
		device_doc.user = None

	if reference_doctype and reference_name:
		device_doc.reference_doctype = reference_doctype
		device_doc.reference_name = reference_name

	device_doc.save(ignore_permissions=True)

	auto_topics = frappe.get_all(
		"FCM Topic",
		filters={"fcm_app": resolved_app, "enabled": 1, "auto_subscribe_on_register": 1},
		pluck="topic_name",
	)
	requested_topics = _normalize_topic_list(topics)
	all_topics = list(dict.fromkeys([*auto_topics, *requested_topics]))

	topic_sync = {"subscribed": [], "failed": []}
	if all_topics:
		try:
			topic_sync = sync_device_topics(device_doc, subscribe=all_topics)
		except Exception as exc:
			frappe.log_error(frappe.get_traceback(), "Next FCM Topic Auto-Subscribe Error")
			_record_api_error_log(
				"register_device:auto_subscribe_topics",
				exc,
				{
					"fcm_app": resolved_app,
					"device_id": device_id,
					"fcm_token": token,
					"topics": all_topics,
					"user": device_doc.user,
					"reference_doctype": device_doc.reference_doctype,
					"reference_name": device_doc.reference_name,
				},
			)
			topic_sync["failed"].append({"error": str(exc)})

	return {
		"status": "success",
		"device_name": device_doc.name,
		"is_new": is_new,
		"fcm_app": device_doc.fcm_app,
		"user": device_doc.user,
		"reference_doctype": device_doc.reference_doctype,
		"reference_name": device_doc.reference_name,
		"subscribed_topics": [row.topic_name for row in (device_doc.subscribed_topics or [])],
		"topic_sync": topic_sync,
	}


@frappe.whitelist(allow_guest=True)
@_log_api_errors("unregister_device")
def unregister_device(
	fcm_token: str | None = None,
	device_id: str | None = None,
	fcm_app: str | None = None,
	clear_user: int | str = 1,
):
	"""Deactivate a registered FCM Device (e.g. on user logout)."""
	token = (fcm_token or "").strip()
	if not token and not device_id:
		frappe.throw(_("fcm_token or device_id is required."), frappe.ValidationError)

	filters = {}
	if token:
		filters["token_hash"] = compute_token_hash(token)
	else:
		filters["device_id"] = device_id.strip()
		if fcm_app:
			filters["fcm_app"] = fcm_app

	device_name = frappe.db.get_value("FCM Device", filters, "name")
	if not device_name:
		return {"status": "not_found", "message": _("Device record not found.")}

	device_doc = frappe.get_doc("FCM Device", device_name)
	session_user = frappe.session.user
	if session_user == "Guest":
		if not token or compute_token_hash(token) != device_doc.token_hash:
			frappe.throw(_("Valid fcm_token is required to unregister as Guest."), frappe.PermissionError)
	elif device_doc.user and device_doc.user != session_user and "System Manager" not in frappe.get_roles():
		frappe.throw(_("Not permitted to unregister another user's device."), frappe.PermissionError)

	prev_user = device_doc.user
	device_doc.is_active = 0
	if cint(clear_user):
		device_doc.user = None
	device_doc.save(ignore_permissions=True)
	if cint(clear_user) and prev_user and prev_user != "Guest":
		device_doc._refresh_user_after_deactivate(prev_user, removed_token=device_doc.fcm_token)

	return {"status": "success", "device_name": device_doc.name, "message": _("Device deactivated.")}


@frappe.whitelist(allow_guest=True)
@_log_api_errors("manage_topic_subscription")
def manage_topic_subscription(
	fcm_token: str,
	subscribe=None,
	unsubscribe=None,
):
	"""Subscribe or unsubscribe a registered device from one or more FCM Topics."""
	token = (fcm_token or "").strip()
	if not token:
		frappe.throw(_("fcm_token is required."), frappe.ValidationError)

	token_hash = compute_token_hash(token)
	device_name = frappe.db.get_value("FCM Device", {"token_hash": token_hash}, "name")
	if not device_name:
		frappe.throw(_("Device not registered. Call register_device first."), frappe.DoesNotExistError)

	device_doc = frappe.get_doc("FCM Device", device_name)
	result = sync_device_topics(device_doc, subscribe=subscribe, unsubscribe=unsubscribe)
	return {"status": "success", "device_name": device_doc.name, **result}


def _resolve_inbox_scope(
	fcm_app: str | None = None,
	device_id: str | None = None,
	fcm_token: str | None = None,
	user: str | None = None,
) -> tuple[dict, list | None, dict]:
	"""Build safe filters scoping FCM Inbox to the current user or verified device."""
	session_user = frappe.session.user
	filters = {}
	if fcm_app:
		filters["fcm_app"] = fcm_app

	token = (fcm_token or "").strip()
	if token and device_id:
		device_filters = {"token_hash": compute_token_hash(token), "device_id": device_id.strip()}
		if fcm_app:
			device_filters["fcm_app"] = fcm_app
		device = frappe.db.get_value(
			"FCM Device",
			device_filters,
			["name", "user"],
			as_dict=True,
		)
		if not device:
			frappe.throw(_("Invalid device_id or fcm_token."), frappe.PermissionError)

		if device.user and device.user != "Guest":
			return (
				filters,
				[["user", "=", device.user], ["fcm_device", "=", device.name]],
				{"user": device.user, "fcm_device": device.name},
			)

		filters["fcm_device"] = device.name
		return filters, None, {"fcm_device": device.name}

	if user and user.strip():
		requested_user = user.strip()
		if session_user != "Guest" and (
			requested_user == session_user or "System Manager" in frappe.get_roles()
		):
			filters["user"] = requested_user
			return filters, None, {"user": requested_user}

	if session_user != "Guest":
		filters["user"] = session_user
		return filters, None, {"user": session_user}

	frappe.throw(
		_("Authenticated session or both device_id and fcm_token are required."),
		frappe.PermissionError,
	)


@frappe.whitelist(allow_guest=True)
@_log_api_errors("get_notifications")
def get_notifications(
	limit: int | str = 20,
	offset: int | str = 0,
	language: str | None = None,
	fcm_app: str | None = None,
	device_id: str | None = None,
	fcm_token: str | None = None,
	user: str | None = None,
	unread_only: int | str = 0,
):
	"""Fetch paginated in-app notification inbox items for the current user or verified device."""
	filters, or_filters, _scope_info = _resolve_inbox_scope(
		fcm_app=fcm_app, device_id=device_id, fcm_token=fcm_token, user=user
	)
	unread_filters = {**filters, "is_read": 0}

	if cint(unread_only):
		filters["is_read"] = 0

	limit_val = min(max(cint(limit) or 20, 1), 100)
	offset_val = max(cint(offset) or 0, 0)
	lang = "ar" if (language or "").strip().lower() == "ar" else "en"

	rows = frappe.get_all(
		"FCM Inbox",
		filters=filters,
		or_filters=or_filters,
		fields=[
			"name",
			"fcm_app",
			"title_en",
			"body_en",
			"title_ar",
			"body_ar",
			"image",
			"action_type",
			"route_doctype",
			"route_docname",
			"custom_route",
			"external_url",
			"extra_data",
			"is_read",
			"read_at",
			"sent_at",
			"fcm_log",
		],
		order_by="sent_at desc, creation desc",
		limit_start=offset_val,
		limit_page_length=limit_val,
	)

	items = []
	for row in rows:
		fallback = "en" if lang == "ar" else "ar"
		items.append(
			{
				"id": row.name,
				"fcm_app": row.fcm_app,
				"title": row.get(f"title_{lang}") or row.get(f"title_{fallback}") or "",
				"body": row.get(f"body_{lang}") or row.get(f"body_{fallback}") or "",
				"title_en": row.title_en or "",
				"body_en": row.body_en or "",
				"title_ar": row.title_ar or "",
				"body_ar": row.body_ar or "",
				"image": row.image or "",
				"action_type": row.action_type or "None",
				"route_doctype": row.route_doctype or "",
				"route_docname": row.route_docname or "",
				"custom_route": row.custom_route or "",
				"external_url": row.external_url or "",
				"extra_data": row.extra_data or "",
				"is_read": bool(row.is_read),
				"read_at": row.read_at,
				"sent_at": row.sent_at,
				"fcm_log": row.fcm_log,
			}
		)

	count_rows = frappe.get_all(
		"FCM Inbox",
		filters=unread_filters,
		or_filters=or_filters,
		fields=["count(name) as cnt"],
	)
	unread_count = cint(count_rows[0].cnt) if count_rows else 0
	return {"unread_count": unread_count, "items": items}


@frappe.whitelist(allow_guest=True)
@_log_api_errors("mark_as_read")
def mark_as_read(
	inbox_id: str,
	device_id: str | None = None,
	fcm_token: str | None = None,
	user: str | None = None,
):
	"""Mark a single FCM Inbox entry as read."""
	_filters, _or_filters, scope_info = _resolve_inbox_scope(
		device_id=device_id, fcm_token=fcm_token, user=user
	)
	inbox = frappe.get_doc("FCM Inbox", inbox_id)

	allowed = (scope_info.get("user") and inbox.user == scope_info["user"]) or (
		scope_info.get("fcm_device") and inbox.fcm_device == scope_info["fcm_device"]
	)
	if not allowed:
		frappe.throw(_("Not permitted to update this inbox notification."), frappe.PermissionError)

	if not inbox.is_read:
		inbox.is_read = 1
		inbox.read_at = now_datetime()
		inbox.save(ignore_permissions=True)

	return {"status": "success", "id": inbox.name, "is_read": True}


@frappe.whitelist(allow_guest=True)
@_log_api_errors("mark_all_as_read")
def mark_all_as_read(
	fcm_app: str | None = None,
	device_id: str | None = None,
	fcm_token: str | None = None,
	user: str | None = None,
):
	"""Mark all unread FCM Inbox entries for the user or verified device as read."""
	filters, or_filters, _scope_info = _resolve_inbox_scope(
		fcm_app=fcm_app, device_id=device_id, fcm_token=fcm_token, user=user
	)
	filters["is_read"] = 0
	unread_names = frappe.get_all("FCM Inbox", filters=filters, or_filters=or_filters, pluck="name")
	now = now_datetime()
	for name in unread_names:
		frappe.db.set_value("FCM Inbox", name, {"is_read": 1, "read_at": now}, update_modified=False)

	return {"status": "success", "updated_count": len(unread_names)}


@frappe.whitelist()
@_log_api_errors("send_notification")
def send_notification(
	title_en: str = "",
	body_en: str = "",
	title_ar: str = "",
	body_ar: str = "",
	user: str | None = None,
	reference_doctype: str | None = None,
	reference_name: str | None = None,
	fcm_app: str | None = None,
	image: str | None = None,
	action_type: str = "None",
	route_doctype: str | None = None,
	route_docname: str | None = None,
	custom_route: str | None = None,
	external_url: str | None = None,
	extra_data: str | None = None,
	notification_type: str = "Push Notification",
):
	"""Programmatic / REST API to send an immediate FCM notification to a User or DocType entity."""
	frappe.only_for("System Manager")
	from next_fcm.services.recipient_resolver import resolve_devices_for_entity
	from next_fcm.services.sender import send_to_devices

	settings = get_fcm_settings()
	default_lang = settings.default_language or "en"

	if user:
		devices = resolve_devices_for_entity("User", user, fcm_app=fcm_app, default_language=default_lang)
	elif reference_doctype and reference_name:
		devices = resolve_devices_for_entity(
			reference_doctype, reference_name, fcm_app=fcm_app, default_language=default_lang
		)
	else:
		frappe.throw(_("Either user or reference_doctype + reference_name is required."))

	payload = {
		"notification_type": notification_type,
		"title_en": title_en,
		"body_en": body_en,
		"title_ar": title_ar,
		"body_ar": body_ar,
		"image": image,
		"action_type": action_type,
		"route_doctype": route_doctype,
		"route_docname": route_docname,
		"custom_route": custom_route,
		"external_url": external_url,
		"extra_data": extra_data,
	}
	log_doc = send_to_devices(
		devices=devices,
		payload=payload,
		fcm_app=fcm_app,
		source_type="API Call",
		reference_doctype=reference_doctype,
		reference_name=reference_name,
		target_summary=f"API ({user or f'{reference_doctype}: {reference_name}'})",
	)
	return {
		"status": log_doc.status,
		"log_name": log_doc.name,
		"success_count": log_doc.success_count,
		"failure_count": log_doc.failure_count,
	}
