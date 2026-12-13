import frappe
from frappe.utils import cint

from next_fcm.services.firebase_client import get_fcm_settings
from next_fcm.services.recipient_resolver import (
	deduplicate_devices,
	resolve_devices_for_entity,
	resolve_target_row_devices,
)

CACHE_KEY = "next_fcm_event_rules"

IGNORED_DOCTYPES = {
	"FCM Settings",
	"FCM App",
	"FCM Topic",
	"FCM Device",
	"FCM Device Topic",
	"FCM Notification",
	"FCM Notification Target",
	"FCM Event Rule",
	"FCM Inbox",
	"FCM Log",
	"FCM Log Detail",
	"Error Log",
	"Activity Log",
	"Route History",
	"Scheduled Job Log",
	"Version",
	"Access Log",
	"Comment",
	"Notification Log",
}

EVENT_METHOD_MAP = {
	"after_insert": {"After Insert"},
	"on_update": {"On Update", "Value Change", "Workflow State Change"},
	"on_submit": {"On Submit"},
	"on_cancel": {"On Cancel"},
	"on_trash": {"On Trash"},
}


def clear_event_rules_cache():
	frappe.cache().delete_value(CACHE_KEY)


def get_cached_event_rules() -> dict[str, list[dict]]:
	cached = frappe.cache().get_value(CACHE_KEY)
	if cached is not None:
		return cached

	if not frappe.db.table_exists("FCM Event Rule"):
		return {}

	rules = frappe.get_all(
		"FCM Event Rule",
		filters={"enabled": 1},
		fields=["*"],
	)
	grouped: dict[str, list[dict]] = {}
	for rule in rules:
		grouped.setdefault(rule["document_type"], []).append(rule)

	frappe.cache().set_value(CACHE_KEY, grouped)
	return grouped


def _rule_matches_event(doc, rule: dict, hook_method: str) -> bool:
	allowed_events = EVENT_METHOD_MAP.get(hook_method, set())
	event_name = rule.get("event")
	if event_name not in allowed_events:
		return False

	if event_name == "Value Change":
		watch_field = rule.get("watch_field")
		if not watch_field or not doc.has_value_changed(watch_field):
			return False

	if event_name == "Workflow State Change":
		if not doc.has_value_changed("workflow_state"):
			return False
		target_state = (rule.get("workflow_state") or "").strip()
		if target_state and doc.get("workflow_state") != target_state:
			return False

	condition = (rule.get("condition") or "").strip()
	if condition:
		try:
			passed = frappe.safe_eval(condition, None, {"doc": doc, "frappe": frappe})
			if not passed:
				return False
		except Exception:
			frappe.log_error(frappe.get_traceback(), f"Next FCM Rule Condition Error: {rule.get('name')}")
			return False

	return True


def _resolve_field_entity(doc, fieldname: str) -> tuple[str | None, str | None]:
	value = doc.get(fieldname)
	if not value:
		return None, None

	meta = frappe.get_meta(doc.doctype)
	df = meta.get_field(fieldname)
	if df:
		if df.fieldtype == "Link" and df.options:
			return df.options, str(value)
		if df.fieldtype == "Dynamic Link" and df.options:
			target_dt = doc.get(df.options)
			return (str(target_dt), str(value)) if target_dt else (None, None)

	if fieldname in ("owner", "modified_by"):
		return "User", str(value)

	return "User", str(value)


def _resolve_rule_devices(doc, rule: dict, default_language: str) -> list[dict]:
	source = rule.get("recipient_source")
	fcm_app = rule.get("fcm_app") or None

	if source == "Field on Document" and rule.get("recipient_field"):
		target_dt, target_name = _resolve_field_entity(doc, rule["recipient_field"])
		return resolve_devices_for_entity(
			target_dt,
			target_name,
			fcm_app=fcm_app,
			default_language=default_language,
		)

	if source == "Child Table Field" and rule.get("child_table_field") and rule.get("child_recipient_field"):
		rows = doc.get(rule["child_table_field"]) or []
		meta = frappe.get_meta(doc.doctype)
		table_df = meta.get_field(rule["child_table_field"])
		if not table_df or not table_df.options:
			return []
		child_meta = frappe.get_meta(table_df.options)
		child_df = child_meta.get_field(rule["child_recipient_field"])

		raw_devices = []
		for row in rows:
			val = row.get(rule["child_recipient_field"])
			if not val:
				continue
			if child_df and child_df.fieldtype == "Link" and child_df.options:
				target_dt = child_df.options
			elif child_df and child_df.fieldtype == "Dynamic Link" and child_df.options:
				target_dt = row.get(child_df.options)
			else:
				target_dt = "User"
			if target_dt:
				raw_devices.extend(
					resolve_devices_for_entity(
						target_dt,
						str(val),
						fcm_app=fcm_app,
						default_language=default_language,
					)
				)
		return deduplicate_devices(raw_devices, default_language=default_language)

	if source == "Fixed Audience":
		fixed_type = rule.get("fixed_target_type")
		if fixed_type == "User" and rule.get("fixed_user"):
			return deduplicate_devices(
				resolve_target_row_devices({"target_type": "User", "user": rule["fixed_user"]}, fcm_app=fcm_app),
				default_language=default_language,
			)
		if fixed_type == "Role" and rule.get("fixed_role"):
			return deduplicate_devices(
				resolve_target_row_devices({"target_type": "Role", "role": rule["fixed_role"]}, fcm_app=fcm_app),
				default_language=default_language,
			)

	return []


def _render_template(template_text: str | None, doc) -> str:
	if not template_text:
		return ""
	return frappe.render_template(template_text, {"doc": doc})


def _build_rule_payload(doc, rule: dict) -> dict:
	image = None
	if rule.get("image_field") and doc.get(rule["image_field"]):
		image = doc.get(rule["image_field"])
	elif rule.get("image"):
		image = rule["image"]

	if cint(rule.get("route_to_triggered_doc")):
		action_type = "DocType Record"
		route_doctype = doc.doctype
		route_docname = doc.name
		custom_route = None
		external_url = None
	else:
		action_type = rule.get("action_type") or "None"
		route_doctype = rule.get("route_doctype")
		route_docname = _render_template(rule.get("route_docname"), doc)
		custom_route = _render_template(rule.get("custom_route"), doc)
		external_url = _render_template(rule.get("external_url"), doc)

	return {
		"notification_type": rule.get("notification_type") or "Push Notification",
		"title_en": _render_template(rule.get("title_en"), doc),
		"body_en": _render_template(rule.get("body_en"), doc),
		"title_ar": _render_template(rule.get("title_ar"), doc),
		"body_ar": _render_template(rule.get("body_ar"), doc),
		"image": image,
		"action_type": action_type,
		"route_doctype": route_doctype,
		"route_docname": route_docname,
		"custom_route": custom_route,
		"external_url": external_url,
		"extra_data": rule.get("extra_data"),
	}


def handle_doc_event(doc, method: str):
	"""Generic Frappe doc_events hook evaluated for every document lifecycle event."""
	if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_import:
		return
	if doc.doctype in IGNORED_DOCTYPES:
		return

	rules_by_doctype = get_cached_event_rules()
	rules = rules_by_doctype.get(doc.doctype)
	if not rules:
		return

	settings = get_fcm_settings()
	if not cint(settings.enabled):
		return

	default_lang = settings.default_language or "en"

	for rule in rules:
		if not _rule_matches_event(doc, rule, method):
			continue

		payload = _build_rule_payload(doc, rule)
		if rule.get("recipient_source") == "Fixed Audience" and rule.get("fixed_target_type") == "Topic":
			if rule.get("fixed_topic"):
				frappe.enqueue(
					"next_fcm.services.event_handler._dispatch_rule_topic",
					queue="default",
					enqueue_after_commit=True,
					topic_doc_name=rule["fixed_topic"],
					payload=payload,
					fcm_app=rule.get("fcm_app"),
					fcm_event_rule=rule.get("name"),
					reference_doctype=doc.doctype,
					reference_name=doc.name,
				)
			continue

		devices = _resolve_rule_devices(doc, rule, default_language=default_lang)
		if not devices:
			continue

		frappe.enqueue(
			"next_fcm.services.event_handler._dispatch_rule_devices",
			queue="default",
			enqueue_after_commit=True,
			devices=devices,
			payload=payload,
			fcm_app=rule.get("fcm_app"),
			fcm_event_rule=rule.get("name"),
			reference_doctype=doc.doctype,
			reference_name=doc.name,
			target_summary=f"Rule {rule.get('name')} ({len(devices)} devices)",
		)


def _dispatch_rule_devices(
	devices: list[dict],
	payload: dict,
	fcm_app: str | None,
	fcm_event_rule: str,
	reference_doctype: str,
	reference_name: str,
	target_summary: str,
):
	from next_fcm.services.sender import send_to_devices

	send_to_devices(
		devices=devices,
		payload=payload,
		fcm_app=fcm_app,
		source_type="Event Rule",
		fcm_event_rule=fcm_event_rule,
		reference_doctype=reference_doctype,
		reference_name=reference_name,
		target_summary=target_summary,
	)


def _dispatch_rule_topic(
	topic_doc_name: str,
	payload: dict,
	fcm_app: str | None,
	fcm_event_rule: str,
	reference_doctype: str,
	reference_name: str,
):
	from next_fcm.services.sender import send_to_topic

	send_to_topic(
		topic_doc_name=topic_doc_name,
		payload=payload,
		fcm_app=fcm_app,
		source_type="Event Rule",
		fcm_event_rule=fcm_event_rule,
		reference_doctype=reference_doctype,
		reference_name=reference_name,
	)
