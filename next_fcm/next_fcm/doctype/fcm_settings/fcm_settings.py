import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint


class FCMSettings(Document):
	def validate(self):
		batch_size = cint(self.batch_size) or 500
		if batch_size < 1 or batch_size > 500:
			frappe.throw(_("Batch Size must be between 1 and 500 (Firebase multicast limit)."))
		self.batch_size = batch_size

		if cint(self.log_retention_days) < 0:
			frappe.throw(_("Log Retention (Days) cannot be negative."))
		if cint(self.inbox_retention_days) < 0:
			frappe.throw(_("Inbox Retention (Days) cannot be negative."))
