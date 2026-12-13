import re

import frappe
from frappe import _
from frappe.model.document import Document

VALID_TOPIC_RE = re.compile(r"^[a-zA-Z0-9-_.~%]+$")


class FCMTopic(Document):
	def validate(self):
		self.topic_name = (self.topic_name or "").strip()
		if not self.topic_name or not VALID_TOPIC_RE.match(self.topic_name):
			frappe.throw(
				_("Topic Name may only contain letters, numbers, and characters: - _ . ~ %")
			)

		prefix = frappe.db.get_value("FCM App", self.fcm_app, "topic_prefix") or ""
		self.firebase_topic_name = f"{prefix}{self.topic_name}"
