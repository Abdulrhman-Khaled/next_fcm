import frappe


def _get_active_devices(filters: dict, fcm_app: str | None = None) -> list[dict]:
	query_filters = {"is_active": 1, **filters}
	if fcm_app:
		query_filters["fcm_app"] = fcm_app

	return frappe.get_all(
		"FCM Device",
		filters=query_filters,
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


def _get_customer_group_names(customer_group: str, include_sub_groups: bool) -> list[str]:
	if not include_sub_groups:
		return [customer_group]

	bounds = frappe.db.get_value("Customer Group", customer_group, ["lft", "rgt"], as_dict=True)
	if not bounds:
		return [customer_group]

	return frappe.get_all(
		"Customer Group",
		filters={"lft": [">=", bounds.lft], "rgt": ["<=", bounds.rgt]},
		pluck="name",
	)


def _get_role_users(role: str) -> list[str]:
	users = frappe.get_all(
		"Has Role",
		filters={"role": role, "parenttype": "User"},
		pluck="parent",
	)
	if not users:
		return []
	return frappe.get_all(
		"User",
		filters={"name": ["in", list(set(users))], "enabled": 1},
		pluck="name",
	)


def _filter_opt_out_users(devices: list[dict]) -> list[dict]:
	user_names = list({d["user"] for d in devices if d.get("user") and d["user"] != "Guest"})
	if not user_names:
		return devices

	user_rows = frappe.get_all(
		"User",
		filters={"name": ["in", user_names]},
		fields=["name", "enabled", "fcm_enabled", "fcm_language"],
	)
	user_map = {row["name"]: row for row in user_rows}

	filtered = []
	for device in devices:
		user = device.get("user")
		if user and user in user_map:
			u = user_map[user]
			if not u.get("enabled") or not u.get("fcm_enabled"):
				continue
			if u.get("fcm_language"):
				device["effective_language"] = u["fcm_language"]
		filtered.append(device)
	return filtered


def resolve_target_row_devices(row, fcm_app: str | None = None) -> list[dict]:
	"""Resolve a single FCM Notification Target row into matching active FCM Device dicts."""
	target_type = row.get("target_type")

	if target_type == "User" and row.get("user"):
		return _get_active_devices({"user": row.get("user")}, fcm_app=fcm_app)

	if target_type == "Role" and row.get("role"):
		users = _get_role_users(row.get("role"))
		if not users:
			return []
		return _get_active_devices({"user": ["in", users]}, fcm_app=fcm_app)

	if target_type == "Customer Group" and row.get("customer_group"):
		groups = _get_customer_group_names(
			row.get("customer_group"),
			bool(row.get("include_sub_groups", 1)),
		)
		customers = frappe.get_all(
			"Customer",
			filters={"customer_group": ["in", groups], "disabled": 0},
			pluck="name",
		)
		if not customers:
			return []
		return _get_active_devices(
			{"reference_doctype": "Customer", "reference_name": ["in", customers]},
			fcm_app=fcm_app,
		)

	if target_type == "Dynamic DocType" and row.get("reference_doctype") and row.get("reference_name"):
		return _get_active_devices(
			{
				"reference_doctype": row.get("reference_doctype"),
				"reference_name": row.get("reference_name"),
			},
			fcm_app=fcm_app,
		)

	if target_type == "Specific Device" and row.get("fcm_device"):
		return _get_active_devices({"name": row.get("fcm_device")}, fcm_app=fcm_app)

	return []


def deduplicate_devices(devices: list[dict], default_language: str = "en") -> list[dict]:
	"""Deduplicate devices by fcm_token and normalize effective_language."""
	seen_tokens = set()
	unique = []
	for d in _filter_opt_out_users(devices):
		token = (d.get("fcm_token") or "").strip()
		if not token or token in seen_tokens:
			continue
		seen_tokens.add(token)
		lang = d.get("effective_language") or d.get("language") or default_language
		d["effective_language"] = lang if lang in ("en", "ar") else default_language
		unique.append(d)
	return unique


def resolve_notification_devices(notification_doc, default_language: str = "en") -> list[dict]:
	"""Resolve all active devices targeted by an FCM Notification document."""
	fcm_app = notification_doc.fcm_app
	mode = notification_doc.target_mode

	if mode == "Topic":
		return []

	if mode == "All Active Devices":
		raw = _get_active_devices({}, fcm_app=fcm_app)
		return deduplicate_devices(raw, default_language=default_language)

	raw_devices = []
	for row in notification_doc.targets or []:
		raw_devices.extend(resolve_target_row_devices(row, fcm_app=fcm_app))

	return deduplicate_devices(raw_devices, default_language=default_language)


def resolve_devices_for_entity(
	reference_doctype: str,
	reference_name: str,
	fcm_app: str | None = None,
	default_language: str = "en",
) -> list[dict]:
	"""Resolve active devices for a User or any Dynamic Link entity (Customer, Driver, etc.)."""
	if not reference_doctype or not reference_name:
		return []

	if reference_doctype == "User":
		raw = _get_active_devices({"user": reference_name}, fcm_app=fcm_app)
	else:
		raw = _get_active_devices(
			{"reference_doctype": reference_doctype, "reference_name": reference_name},
			fcm_app=fcm_app,
		)
	return deduplicate_devices(raw, default_language=default_language)
