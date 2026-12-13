import json

import frappe
from frappe.utils import get_url


def resolve_absolute_image_url(image_path: str | None) -> str:
	if not image_path:
		return ""
	path = image_path.strip()
	if path.startswith("http://") or path.startswith("https://"):
		return path
	return get_url(path)


def pick_localized_text(payload: dict, language: str) -> tuple[str, str]:
	"""Select (title, body) for a language with graceful fallback to the other language."""
	lang = "ar" if language == "ar" else "en"
	fallback = "en" if lang == "ar" else "ar"

	title = (payload.get(f"title_{lang}") or payload.get(f"title_{fallback}") or "").strip()
	body = (payload.get(f"body_{lang}") or payload.get(f"body_{fallback}") or "").strip()
	return title, body


def build_data_map(payload: dict, log_name: str | None = None) -> dict[str, str]:
	"""Build string-only FCM data dictionary from payload routing & extra_data."""
	data: dict[str, str] = {
		"action_type": str(payload.get("action_type") or "None"),
		"route_doctype": str(payload.get("route_doctype") or ""),
		"route_docname": str(payload.get("route_docname") or ""),
		"route": str(payload.get("custom_route") or ""),
		"url": str(payload.get("external_url") or ""),
		"click_action": "FLUTTER_NOTIFICATION_CLICK",
	}
	if log_name:
		data["notification_log_id"] = str(log_name)

	extra_raw = payload.get("extra_data")
	if extra_raw:
		extra = extra_raw
		if isinstance(extra_raw, str):
			try:
				extra = json.loads(extra_raw)
			except json.JSONDecodeError:
				extra = {}
		if isinstance(extra, dict):
			for key, value in extra.items():
				if key is not None and value is not None:
					data[str(key)] = json.dumps(value) if isinstance(value, (dict, list)) else str(value)

	return data


def build_firebase_multicast_message(
	tokens: list[str],
	payload: dict,
	language: str,
	app_doc,
	log_name: str | None = None,
):
	"""Construct a firebase_admin.messaging.MulticastMessage."""
	from firebase_admin import messaging

	notification_type = payload.get("notification_type") or "Push Notification"
	data_map = build_data_map(payload, log_name=log_name)
	image_url = resolve_absolute_image_url(payload.get("image"))

	if notification_type == "Silent / Data Only":
		title, body = pick_localized_text(payload, language)
		data_map["title"] = title
		data_map["body"] = body
		return messaging.MulticastMessage(
			tokens=tokens,
			data=data_map,
			android=messaging.AndroidConfig(priority="high"),
			apns=messaging.APNSConfig(
				headers={"apns-push-type": "background", "apns-priority": "5"},
				payload=messaging.APNSPayload(aps=messaging.Aps(content_available=True)),
			),
		)

	title, body = pick_localized_text(payload, language)
	notification = messaging.Notification(
		title=title,
		body=body,
		image=image_url or None,
	)
	android_notification = messaging.AndroidNotification(
		channel_id=app_doc.default_android_channel_id or None,
		sound=app_doc.default_sound or "default",
		image=image_url or None,
	)
	apns_payload = messaging.APNSPayload(
		aps=messaging.Aps(
			sound=app_doc.default_sound or "default",
			mutable_content=bool(image_url),
		)
	)
	apns_fcm_options = messaging.APNSFCMOptions(image=image_url) if image_url else None

	return messaging.MulticastMessage(
		tokens=tokens,
		notification=notification,
		data=data_map,
		android=messaging.AndroidConfig(priority="high", notification=android_notification),
		apns=messaging.APNSConfig(payload=apns_payload, fcm_options=apns_fcm_options),
	)


def build_firebase_topic_message(
	firebase_topic: str,
	payload: dict,
	language: str,
	app_doc,
	log_name: str | None = None,
):
	"""Construct a firebase_admin.messaging.Message targeting a Topic."""
	from firebase_admin import messaging

	notification_type = payload.get("notification_type") or "Push Notification"
	data_map = build_data_map(payload, log_name=log_name)
	image_url = resolve_absolute_image_url(payload.get("image"))
	title, body = pick_localized_text(payload, language)

	if notification_type == "Silent / Data Only":
		data_map["title"] = title
		data_map["body"] = body
		return messaging.Message(
			topic=firebase_topic,
			data=data_map,
			android=messaging.AndroidConfig(priority="high"),
			apns=messaging.APNSConfig(
				headers={"apns-push-type": "background", "apns-priority": "5"},
				payload=messaging.APNSPayload(aps=messaging.Aps(content_available=True)),
			),
		)

	return messaging.Message(
		topic=firebase_topic,
		notification=messaging.Notification(title=title, body=body, image=image_url or None),
		data=data_map,
		android=messaging.AndroidConfig(
			priority="high",
			notification=messaging.AndroidNotification(
				channel_id=app_doc.default_android_channel_id or None,
				sound=app_doc.default_sound or "default",
				image=image_url or None,
			),
		),
		apns=messaging.APNSConfig(
			payload=messaging.APNSPayload(
				aps=messaging.Aps(
					sound=app_doc.default_sound or "default",
					mutable_content=bool(image_url),
				)
			),
			fcm_options=messaging.APNSFCMOptions(image=image_url) if image_url else None,
		),
	)
