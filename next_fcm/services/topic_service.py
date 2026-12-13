import json

import frappe
from frappe import _
from frappe.utils import now_datetime

from next_fcm.services.firebase_client import get_firebase_app


def _normalize_topic_list(topics) -> list[str]:
	if not topics:
		return []
	if isinstance(topics, str):
		stripped = topics.strip()
		if stripped.startswith("["):
			try:
				parsed = json.loads(stripped)
				if isinstance(parsed, list):
					return [str(t).strip() for t in parsed if str(t).strip()]
			except json.JSONDecodeError:
				pass
		return [t.strip() for t in stripped.split(",") if t.strip()]
	if isinstance(topics, (list, tuple, set)):
		return [str(t).strip() for t in topics if str(t).strip()]
	return []


def ensure_fcm_topic(fcm_app: str, topic_name: str):
	"""Return an existing FCM Topic doc or create it if allowed."""
	existing = frappe.db.get_value(
		"FCM Topic",
		{"fcm_app": fcm_app, "topic_name": topic_name},
		"name",
	)
	if existing:
		return frappe.get_doc("FCM Topic", existing)

	doc = frappe.get_doc(
		{
			"doctype": "FCM Topic",
			"fcm_app": fcm_app,
			"topic_name": topic_name,
			"enabled": 1,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc


def sync_device_topics(device_doc, subscribe=None, unsubscribe=None) -> dict:
	"""Subscribe/unsubscribe a device's FCM token to topics in Firebase and on FCM Device."""
	subscribe_list = _normalize_topic_list(subscribe)
	unsubscribe_list = _normalize_topic_list(unsubscribe)

	result = {"subscribed": [], "unsubscribed": [], "failed": []}
	if not subscribe_list and not unsubscribe_list:
		return result

	from firebase_admin import messaging

	firebase_app = get_firebase_app(device_doc.fcm_app)
	existing_topics = {row.topic: row for row in (device_doc.subscribed_topics or [])}
	changed = False

	for raw_topic in subscribe_list:
		topic_doc = ensure_fcm_topic(device_doc.fcm_app, raw_topic)
		if not topic_doc.enabled:
			result["failed"].append({"topic": raw_topic, "error": _("Topic is disabled")})
			continue

		resp = messaging.subscribe_to_tokens(
			[device_doc.fcm_token],
			topic_doc.firebase_topic_name,
			app=firebase_app,
		)
		if resp.failure_count == 0:
			result["subscribed"].append(topic_doc.topic_name)
			if topic_doc.name not in existing_topics:
				device_doc.append(
					"subscribed_topics",
					{
						"topic": topic_doc.name,
						"topic_name": topic_doc.topic_name,
						"subscribed_at": now_datetime(),
					},
				)
				changed = True
		else:
			err_reason = resp.errors[0].reason if resp.errors else "Unknown Firebase error"
			result["failed"].append({"topic": raw_topic, "error": err_reason})

	for raw_topic in unsubscribe_list:
		topic_name_doc = frappe.db.get_value(
			"FCM Topic",
			{"fcm_app": device_doc.fcm_app, "topic_name": raw_topic},
			["name", "firebase_topic_name"],
			as_dict=True,
		)
		prefix = frappe.db.get_value("FCM App", device_doc.fcm_app, "topic_prefix") or ""
		fb_topic = topic_name_doc.firebase_topic_name if topic_name_doc else f"{prefix}{raw_topic}"

		resp = messaging.unsubscribe_from_tokens(
			[device_doc.fcm_token],
			fb_topic,
			app=firebase_app,
		)
		if resp.failure_count == 0:
			result["unsubscribed"].append(raw_topic)
			if topic_name_doc and topic_name_doc.name in existing_topics:
				device_doc.subscribed_topics = [
					row for row in device_doc.subscribed_topics if row.topic != topic_name_doc.name
				]
				changed = True
		else:
			err_reason = resp.errors[0].reason if resp.errors else "Unknown Firebase error"
			result["failed"].append({"topic": raw_topic, "error": err_reason})

	if changed:
		device_doc.save(ignore_permissions=True)

	return result
