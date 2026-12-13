import calendar
from datetime import datetime, time, timedelta

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, getdate, now_datetime

WEEKDAY_MAP = {
	"Monday": 0,
	"Tuesday": 1,
	"Wednesday": 2,
	"Thursday": 3,
	"Friday": 4,
	"Saturday": 5,
	"Sunday": 6,
}


def _parse_time_of_day(time_val) -> time:
	if not time_val:
		return time(9, 0, 0)
	if isinstance(time_val, timedelta):
		total_seconds = int(time_val.total_seconds())
		hours = (total_seconds // 3600) % 24
		minutes = (total_seconds % 3600) // 60
		seconds = total_seconds % 60
		return time(hours, minutes, seconds)
	if isinstance(time_val, time):
		return time_val
	parts = str(time_val).split(":")
	return time(int(parts[0]), int(parts[1]) if len(parts) > 1 else 0, int(float(parts[2])) if len(parts) > 2 else 0)


def compute_next_run(doc, from_dt: datetime | None = None) -> datetime | None:
	"""Compute the next execution datetime for a Scheduled Once or Recurring notification."""
	base = get_datetime(from_dt or now_datetime())

	if doc.schedule_type == "Scheduled Once":
		return get_datetime(doc.scheduled_datetime) if doc.scheduled_datetime else None

	if doc.schedule_type != "Recurring":
		return None

	start_dt = base
	if doc.start_date:
		start_date_obj = getdate(doc.start_date)
		if base.date() < start_date_obj:
			start_dt = datetime.combine(start_date_obj, time(0, 0, 0))

	target_time = _parse_time_of_day(doc.time_of_day)
	freq = doc.frequency

	if freq == "Hourly":
		candidate = base.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
	elif freq == "Every N Hours":
		interval = max(cint(doc.interval_hours) or 1, 1)
		candidate = base + timedelta(hours=interval)
	elif freq == "Daily":
		candidate = datetime.combine(start_dt.date(), target_time)
		if candidate <= base:
			candidate += timedelta(days=1)
	elif freq == "Weekly":
		target_weekday = WEEKDAY_MAP.get(doc.day_of_week or "Thursday", 3)
		days_ahead = (target_weekday - start_dt.weekday()) % 7
		candidate = datetime.combine(start_dt.date() + timedelta(days=days_ahead), target_time)
		if candidate <= base:
			candidate += timedelta(days=7)
	elif freq == "Monthly":
		target_day = min(max(cint(doc.day_of_month) or 1, 1), 31)
		year, month = start_dt.year, start_dt.month
		last_day = calendar.monthrange(year, month)[1]
		candidate = datetime(year, month, min(target_day, last_day), target_time.hour, target_time.minute, target_time.second)
		if candidate <= base:
			if month == 12:
				year, month = year + 1, 1
			else:
				month += 1
			last_day = calendar.monthrange(year, month)[1]
			candidate = datetime(
				year,
				month,
				min(target_day, last_day),
				target_time.hour,
				target_time.minute,
				target_time.second,
			)
	elif freq == "Custom Cron":
		if not doc.cron_expression:
			frappe.throw(_("Cron Expression is required for Custom Cron frequency."))
		try:
			from croniter import croniter
		except ImportError:
			frappe.throw(_("Package 'croniter' is required for Custom Cron expressions."))
		itr = croniter(doc.cron_expression.strip(), max(base, start_dt))
		candidate = itr.get_next(datetime)
	else:
		return None

	if doc.end_date and candidate.date() > getdate(doc.end_date):
		return None

	return candidate


def process_scheduled_notifications():
	"""Run via Frappe scheduler every minute to dispatch due Scheduled & Recurring notifications."""
	current = now_datetime()
	due_names = frappe.get_all(
		"FCM Notification",
		filters={
			"docstatus": 1,
			"status": ["in", ["Scheduled", "Active Recurring"]],
			"next_run_at": ["<=", current],
		},
		pluck="name",
	)

	for name in due_names:
		doc = frappe.get_doc("FCM Notification", name)
		if doc.schedule_type == "Recurring":
			next_dt = compute_next_run(doc, from_dt=current)
			if next_dt:
				frappe.db.set_value("FCM Notification", name, "next_run_at", next_dt, update_modified=False)
			else:
				frappe.db.set_value(
					"FCM Notification",
					name,
					{"next_run_at": None, "status": "Sent"},
					update_modified=False,
				)
		else:
			frappe.db.set_value(
				"FCM Notification",
				name,
				{"next_run_at": None, "status": "Queued"},
				update_modified=False,
			)

		frappe.enqueue(
			"next_fcm.services.sender.dispatch_fcm_notification",
			queue="default",
			enqueue_after_commit=True,
			notification_name=name,
		)
