import json
import time
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from next_fcm.services.firebase_client import (
	get_fcm_settings,
	get_firebase_app,
	resolve_fcm_app_name,
)
from next_fcm.services.payload_builder import (
	build_firebase_multicast_message,
	build_firebase_topic_message,
	resolve_absolute_image_url,
)
from next_fcm.services.recipient_resolver import deduplicate_devices, resolve_notification_devices

INVALID_TOKEN_CODES = {
	"UNREGISTERED",
	"NOT_FOUND",
	"INVALID_ARGUMENT",
	"SENDER_ID_MISMATCH",
}


def _send_multicast_compat(messaging, multicast_message, dry_run: bool, app):
	sender_fn = getattr(messaging, "send_each_for_multicast", None) or messaging.send_multicast
	return sender_fn(multicast_message, dry_run=dry_run, app=app)


def _deactivate_invalid_device(device_name: str, error_code: str, error_msg: str):
	frappe.db.set_value(
		"FCM Device",
		device_name,
		{
			"is_active": 0,
			"last_error": f"[{error_code}] {error_msg}"[:500],
		},
		update_modified=False,
	)


def _create_inbox_entries(devices: list[dict], payload: dict, log_name: str):
	if not devices:
		return

	sent_at = now_datetime()
	image_url = resolve_absolute_image_url(payload.get("image"))
	for d in devices:
		inbox = frappe.get_doc(
			{
				"doctype": "FCM Inbox",
				"fcm_app": d.get("fcm_app"),
				"user": d.get("user") if d.get("user") != "Guest" else None,
				"fcm_device": d.get("name"),
				"device_id": d.get("device_id"),
				"reference_doctype": d.get("reference_doctype"),
				"reference_name": d.get("reference_name"),
				"title_en": payload.get("title_en") or "",
				"body_en": payload.get("body_en") or "",
				"title_ar": payload.get("title_ar") or "",
				"body_ar": payload.get("body_ar") or "",
				"image": image_url,
				"action_type": payload.get("action_type") or "None",
				"route_doctype": payload.get("route_doctype") or None,
				"route_docname": payload.get("route_docname") or None,
				"custom_route": payload.get("custom_route") or None,
				"external_url": payload.get("external_url") or None,
				"extra_data": payload.get("extra_data") or None,
				"fcm_log": log_name,
				"sent_at": sent_at,
				"is_read": 0,
			}
		)
		inbox.insert(ignore_permissions=True)


def _create_log_doc(
	*,
	source_type: str,
	fcm_app: str | None,
	status: str,
	dry_run: bool,
	total_targeted: int,
	success_count: int,
	failure_count: int,
	duration_ms: int,
	payload: dict,
	target_summary: str = "",
	error_summary: str = "",
	fcm_notification: str | None = None,
	fcm_event_rule: str | None = None,
	reference_doctype: str | None = None,
	reference_name: str | None = None,
	topic: str | None = None,
	details: list[dict] | None = None,
):
	log_doc = frappe.get_doc(
		{
			"doctype": "FCM Log",
			"source_type": source_type,
			"fcm_app": fcm_app,
			"status": status,
			"dry_run": cint(dry_run),
			"sent_at": now_datetime(),
			"duration_ms": duration_ms,
			"fcm_notification": fcm_notification,
			"fcm_event_rule": fcm_event_rule,
			"reference_doctype": reference_doctype,
			"reference_name": reference_name,
			"topic": topic,
			"total_targeted": total_targeted,
			"success_count": success_count,
			"failure_count": failure_count,
			"target_summary": target_summary,
			"error_summary": error_summary,
			"payload_snapshot": json.dumps(payload, ensure_ascii=False, default=str),
			"details": details or [],
		}
	)
	log_doc.insert(ignore_permissions=True)
	return log_doc


def send_to_devices(
	devices: list[dict],
	payload: dict,
	fcm_app: str | None = None,
	source_type: str = "API Call",
	fcm_notification: str | None = None,
	fcm_event_rule: str | None = None,
	reference_doctype: str | None = None,
	reference_name: str | None = None,
	target_summary: str = "",
):
	"""Send a notification payload to a list of device dicts, grouped by FCM App and language."""
	start_ts = time.monotonic()
	settings = get_fcm_settings()
	dry_run = bool(cint(settings.dry_run_mode))

	if not cint(settings.enabled):
		return _create_log_doc(
			source_type=source_type,
			fcm_app=fcm_app,
			status="Skipped",
			dry_run=dry_run,
			total_targeted=len(devices),
			success_count=0,
			failure_count=0,
			duration_ms=0,
			payload=payload,
			target_summary=target_summary,
			error_summary=_("FCM Service is disabled in FCM Settings."),
			fcm_notification=fcm_notification,
			fcm_event_rule=fcm_event_rule,
			reference_doctype=reference_doctype,
			reference_name=reference_name,
		)

	unique_devices = deduplicate_devices(devices, default_language=settings.default_language or "en")
	if not unique_devices:
		return _create_log_doc(
			source_type=source_type,
			fcm_app=fcm_app,
			status="Skipped",
			dry_run=dry_run,
			total_targeted=0,
			success_count=0,
			failure_count=0,
			duration_ms=0,
			payload=payload,
			target_summary=target_summary,
			error_summary=_("No active devices matched the target criteria."),
			fcm_notification=fcm_notification,
			fcm_event_rule=fcm_event_rule,
			reference_doctype=reference_doctype,
			reference_name=reference_name,
		)

	from firebase_admin import messaging

	batch_size = min(max(cint(settings.batch_size) or 500, 1), 500)
	auto_cleanup = bool(cint(settings.auto_cleanup_invalid_tokens))
	log_success_details = bool(cint(settings.log_success_details))

	# Create placeholder log first so log_name can be embedded in FCM data payload
	log_doc = _create_log_doc(
		source_type=source_type,
		fcm_app=fcm_app or unique_devices[0].get("fcm_app"),
		status="Partial Success",
		dry_run=dry_run,
		total_targeted=len(unique_devices),
		success_count=0,
		failure_count=0,
		duration_ms=0,
		payload=payload,
		target_summary=target_summary,
		fcm_notification=fcm_notification,
		fcm_event_rule=fcm_event_rule,
		reference_doctype=reference_doctype,
		reference_name=reference_name,
	)

	grouped = defaultdict(list)
	for d in unique_devices:
		app_key = d.get("fcm_app") or resolve_fcm_app_name(fcm_app)
		grouped[(app_key, d["effective_language"])].append(d)

	success_count = 0
	failure_count = 0
	detail_rows = []
	delivered_devices = []
	errors = []

	for (app_name, lang), group_devices in grouped.items():
		try:
			firebase_app = get_firebase_app(app_name)
			app_doc = frappe.get_cached_doc("FCM App", app_name)
		except Exception as exc:
			err_msg = str(exc)
			errors.append(f"{app_name}: {err_msg}")
			for d in group_devices:
				failure_count += 1
				detail_rows.append(
					{
						"fcm_device": d.get("name"),
						"user": d.get("user"),
						"status": "Failed",
						"error_code": "APP_INIT_ERROR",
						"error_message": err_msg[:500],
					}
				)
			continue

		for offset in range(0, len(group_devices), batch_size):
			chunk = group_devices[offset : offset + batch_size]
			tokens = [d["fcm_token"] for d in chunk]
			msg = build_firebase_multicast_message(
				tokens=tokens,
				payload=payload,
				language=lang,
				app_doc=app_doc,
				log_name=log_doc.name,
			)
			try:
				batch_resp = _send_multicast_compat(messaging, msg, dry_run=dry_run, app=firebase_app)
			except Exception as exc:
				err_msg = str(exc)
				errors.append(err_msg)
				for d in chunk:
					failure_count += 1
					detail_rows.append(
						{
							"fcm_device": d.get("name"),
							"user": d.get("user"),
							"status": "Failed",
							"error_code": "BATCH_SEND_ERROR",
							"error_message": err_msg[:500],
						}
					)
				continue

			for idx, resp in enumerate(batch_resp.responses):
				d = chunk[idx]
				if resp.success:
					success_count += 1
					delivered_devices.append(d)
					if log_success_details:
						detail_rows.append(
							{
								"fcm_device": d.get("name"),
								"user": d.get("user"),
								"status": "Success",
								"message_id": resp.message_id or "",
							}
						)
				else:
					failure_count += 1
					exc = resp.exception
					err_code = getattr(exc, "code", None) or type(exc).__name__
					err_msg = str(exc)
					detail_rows.append(
						{
							"fcm_device": d.get("name"),
							"user": d.get("user"),
							"status": "Failed",
							"error_code": str(err_code)[:140],
							"error_message": err_msg[:500],
						}
					)
					if auto_cleanup and d.get("name") and str(err_code).upper() in INVALID_TOKEN_CODES:
						_deactivate_invalid_device(d["name"], str(err_code), err_msg)

	if success_count > 0 and failure_count == 0:
		final_status = "Success"
	elif success_count > 0 and failure_count > 0:
		final_status = "Partial Success"
	else:
		final_status = "Failed"

	duration_ms = int((time.monotonic() - start_ts) * 1000)
	log_doc.status = final_status
	log_doc.success_count = success_count
	log_doc.failure_count = failure_count
	log_doc.duration_ms = duration_ms
	log_doc.error_summary = "\n".join(errors)[:500] if errors else ""
	for row in detail_rows:
		log_doc.append("details", row)
	log_doc.save(ignore_permissions=True)

	if cint(settings.enable_in_app_inbox) and not dry_run and delivered_devices:
		_create_inbox_entries(delivered_devices, payload, log_doc.name)

	return log_doc


def send_to_topic(
	topic_doc_name: str,
	payload: dict,
	fcm_app: str | None = None,
	source_type: str = "Notification",
	fcm_notification: str | None = None,
	fcm_event_rule: str | None = None,
	reference_doctype: str | None = None,
	reference_name: str | None = None,
):
	"""Send a notification directly to an FCM Topic."""
	start_ts = time.monotonic()
	settings = get_fcm_settings()
	dry_run = bool(cint(settings.dry_run_mode))

	topic_doc = frappe.get_doc("FCM Topic", topic_doc_name)
	resolved_app = fcm_app or topic_doc.fcm_app

	if not cint(settings.enabled):
		return _create_log_doc(
			source_type=source_type,
			fcm_app=resolved_app,
			status="Skipped",
			dry_run=dry_run,
			total_targeted=1,
			success_count=0,
			failure_count=0,
			duration_ms=0,
			payload=payload,
			topic=topic_doc.firebase_topic_name,
			target_summary=f"Topic: {topic_doc.topic_name}",
			error_summary=_("FCM Service is disabled in FCM Settings."),
			fcm_notification=fcm_notification,
			fcm_event_rule=fcm_event_rule,
			reference_doctype=reference_doctype,
			reference_name=reference_name,
		)

	from firebase_admin import messaging

	log_doc = _create_log_doc(
		source_type=source_type,
		fcm_app=resolved_app,
		status="Partial Success",
		dry_run=dry_run,
		total_targeted=1,
		success_count=0,
		failure_count=0,
		duration_ms=0,
		payload=payload,
		topic=topic_doc.firebase_topic_name,
		target_summary=f"Topic: {topic_doc.firebase_topic_name}",
		fcm_notification=fcm_notification,
		fcm_event_rule=fcm_event_rule,
		reference_doctype=reference_doctype,
		reference_name=reference_name,
	)

	try:
		firebase_app = get_firebase_app(resolved_app)
		app_doc = frappe.get_cached_doc("FCM App", resolved_app)
		lang = payload.get("topic_language") or settings.default_language or "en"
		msg = build_firebase_topic_message(
			firebase_topic=topic_doc.firebase_topic_name,
			payload=payload,
			language=lang,
			app_doc=app_doc,
			log_name=log_doc.name,
		)
		message_id = messaging.send(msg, dry_run=dry_run, app=firebase_app)
		log_doc.status = "Success"
		log_doc.success_count = 1
		log_doc.failure_count = 0
		log_doc.error_summary = f"Message ID: {message_id}"
	except Exception as exc:
		log_doc.status = "Failed"
		log_doc.success_count = 0
		log_doc.failure_count = 1
		log_doc.error_summary = str(exc)[:500]

	log_doc.duration_ms = int((time.monotonic() - start_ts) * 1000)
	log_doc.save(ignore_permissions=True)
	return log_doc


def dispatch_fcm_notification(notification_name: str):
	"""Background worker entrypoint to send a submitted FCM Notification."""
	doc = frappe.get_doc("FCM Notification", notification_name)
	if doc.docstatus != 1:
		return

	settings = get_fcm_settings()
	payload = {
		"notification_type": doc.notification_type,
		"title_en": doc.title_en,
		"body_en": doc.body_en,
		"title_ar": doc.title_ar,
		"body_ar": doc.body_ar,
		"image": doc.image,
		"action_type": doc.action_type,
		"route_doctype": doc.route_doctype,
		"route_docname": doc.route_docname,
		"custom_route": doc.custom_route,
		"external_url": doc.external_url,
		"extra_data": doc.extra_data,
		"topic_language": doc.topic_language or settings.default_language or "en",
	}

	if doc.target_mode == "Topic":
		log_doc = send_to_topic(
			topic_doc_name=doc.topic,
			payload=payload,
			fcm_app=doc.fcm_app,
			source_type="Notification",
			fcm_notification=doc.name,
		)
	else:
		devices = resolve_notification_devices(doc, default_language=settings.default_language or "en")
		log_doc = send_to_devices(
			devices=devices,
			payload=payload,
			fcm_app=doc.fcm_app,
			source_type="Notification",
			fcm_notification=doc.name,
			target_summary=f"{doc.target_mode} ({len(devices)} devices)",
		)

	next_status = log_doc.status
	if doc.schedule_type == "Recurring" and doc.status != "Paused":
		next_status = "Active Recurring"
	elif next_status == "Partial Success":
		next_status = "Partially Sent"
	elif next_status == "Success":
		next_status = "Sent"

	frappe.db.set_value(
		"FCM Notification",
		doc.name,
		{
			"status": next_status,
			"last_sent_at": now_datetime(),
			"last_log": log_doc.name,
		},
		update_modified=False,
	)


def enqueue_resend_for_devices(
	device_names: list[str],
	fcm_app: str | None,
	payload: dict,
	source_type: str = "Notification",
	fcm_notification: str | None = None,
	fcm_event_rule: str | None = None,
	reference_doctype: str | None = None,
	reference_name: str | None = None,
):
	frappe.enqueue(
		"next_fcm.services.sender._run_resend_for_devices",
		queue="default",
		enqueue_after_commit=True,
		device_names=device_names,
		fcm_app=fcm_app,
		payload=payload,
		source_type=source_type,
		fcm_notification=fcm_notification,
		fcm_event_rule=fcm_event_rule,
		reference_doctype=reference_doctype,
		reference_name=reference_name,
	)


def _run_resend_for_devices(
	device_names: list[str],
	fcm_app: str | None,
	payload: dict,
	source_type: str = "Notification",
	fcm_notification: str | None = None,
	fcm_event_rule: str | None = None,
	reference_doctype: str | None = None,
	reference_name: str | None = None,
):
	devices = frappe.get_all(
		"FCM Device",
		filters={"name": ["in", device_names], "is_active": 1},
		fields=[
			"name",
			"fcm_app",
			"fcm_token",
			"device_id",
			"platform",
			"language",
			"user",
			"reference_doctype",
			"reference_name",
		],
	)
	send_to_devices(
		devices=devices,
		payload=payload,
		fcm_app=fcm_app,
		source_type=source_type,
		fcm_notification=fcm_notification,
		fcm_event_rule=fcm_event_rule,
		reference_doctype=reference_doctype,
		reference_name=reference_name,
		target_summary=f"Resend to {len(devices)} device(s)",
	)
