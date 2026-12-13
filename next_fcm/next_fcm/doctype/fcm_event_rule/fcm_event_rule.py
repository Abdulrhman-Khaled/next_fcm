import json

import frappe
from frappe import _
from frappe.model.document import Document

from next_fcm.services.event_handler import clear_event_rules_cache


class FCMEventRule(Document):
	def validate(self):
		if self.extra_data:
			try:
				parsed = json.loads(self.extra_data)
				if not isinstance(parsed, dict):
					frappe.throw(_("Extra Data must be a JSON object."))
			except json.JSONDecodeError as exc:
				frappe.throw(_("Invalid Extra Data JSON: {0}").format(str(exc)))

	def on_update(self):
		clear_event_rules_cache()

	def on_trash(self):
		clear_event_rules_cache()
