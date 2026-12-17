import json
from datetime import datetime
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from next_fcm.api.v1 import get_notifications, mark_as_read, register_device, unregister_device
from next_fcm.services.firebase_client import validate_service_account_json
from next_fcm.services.payload_builder import build_data_map, pick_localized_text
from next_fcm.tasks.scheduler import compute_next_run

SAMPLE_SERVICE_ACCOUNT = json.dumps(
	{
		"type": "service_account",
		"project_id": "next-fcm-test-project",
		"private_key_id": "key-id-123",
		"private_key": "-----BEGIN PRIVATE KEY-----\nTEST\n-----END PRIVATE KEY-----\n",
		"client_email": "firebase-adminsdk@next-fcm-test-project.iam.gserviceaccount.com",
		"client_id": "1234567890",
		"auth_uri": "https://accounts.google.com/o/oauth2/auth",
		"token_uri": "https://oauth2.googleapis.com/token",
	}
)


class TestNextFCM(FrappeTestCase):
	def setUp(self):
		if not frappe.db.exists("FCM App", "Test Customer App"):
			app = frappe.get_doc(
				{
					"doctype": "FCM App",
					"app_name": "Test Customer App",
					"enabled": 1,
					"is_default": 1,
					"service_account_json": SAMPLE_SERVICE_ACCOUNT,
					"topic_prefix": "test_",
				}
			)
			app.insert(ignore_permissions=True)

		frappe.db.set_single_value("FCM Settings", "enabled", 1)
		frappe.db.set_single_value("FCM Settings", "default_fcm_app", "Test Customer App")
		frappe.db.set_single_value("FCM Settings", "allow_guest_reference_binding", 0)

	def test_validate_service_account_json(self):
		parsed = validate_service_account_json(SAMPLE_SERVICE_ACCOUNT)
		self.assertEqual(parsed["project_id"], "next-fcm-test-project")

		with self.assertRaises(frappe.ValidationError):
			validate_service_account_json("{not-json")

		with self.assertRaises(frappe.ValidationError):
			validate_service_account_json(json.dumps({"type": "authorized_user"}))

	def test_register_and_upsert_device_as_authenticated_user(self):
		res1 = register_device(
			fcm_token="token-abc-111",
			device_id="dev-uuid-1",
			platform="Android",
			language="ar",
		)
		self.assertEqual(res1["status"], "success")
		self.assertTrue(res1["is_new"])

		res2 = register_device(
			fcm_token="token-abc-222",
			device_id="dev-uuid-1",
			platform="Android",
			language="en",
		)
		self.assertFalse(res2["is_new"])
		self.assertEqual(res1["device_name"], res2["device_name"])

		dev = frappe.get_doc("FCM Device", res2["device_name"])
		self.assertEqual(dev.fcm_token, "token-abc-222")
		self.assertEqual(dev.language, "en")

		unreg = unregister_device(fcm_token="token-abc-222")
		self.assertEqual(unreg["status"], "success")
		self.assertEqual(frappe.db.get_value("FCM Device", dev.name, "is_active"), 0)

	def test_guest_reference_binding_guard(self):
		original_user = frappe.session.user
		try:
			frappe.set_user("Guest")
			with self.assertRaises(frappe.PermissionError):
				register_device(
					fcm_token="guest-token-blocked",
					device_id="guest-dev-1",
					reference_doctype="User",
					reference_name="Administrator",
				)

			res = register_device(
				fcm_token="guest-token-ok",
				device_id="guest-dev-2",
				platform="iOS",
				language="ar",
			)
			self.assertEqual(res["status"], "success")
			self.assertIsNone(res["user"])
		finally:
			frappe.set_user(original_user)

	def test_localized_payload_and_data_map(self):
		payload = {
			"title_en": "Hello",
			"body_en": "English Body",
			"title_ar": "مرحبا",
			"body_ar": "",
			"action_type": "DocType Record",
			"route_doctype": "Item",
			"route_docname": "ITEM-001",
			"extra_data": json.dumps({"discount": 20}),
		}
		title, body = pick_localized_text(payload, "ar")
		self.assertEqual(title, "مرحبا")
		self.assertEqual(body, "English Body")

		data = build_data_map(payload, log_name="FCM-LOG-00001")
		self.assertEqual(data["route_doctype"], "Item")
		self.assertEqual(data["route_docname"], "ITEM-001")
		self.assertEqual(data["discount"], "20")
		self.assertEqual(data["notification_log_id"], "FCM-LOG-00001")

	def test_weekly_thursday_scheduler_calculation(self):
		mock_doc = frappe._dict(
			{
				"schedule_type": "Recurring",
				"frequency": "Weekly",
				"day_of_week": "Thursday",
				"time_of_day": "10:30:00",
				"start_date": None,
				"end_date": None,
			}
		)
		# 2026-12-13 is a Sunday; next Thursday should be 2026-12-17 10:30:00
		next_dt = compute_next_run(mock_doc, from_dt=datetime(2026, 12, 13, 9, 0, 0))
		self.assertEqual(next_dt, datetime(2026, 12, 17, 10, 30, 0))

	def test_inbox_query_and_mark_read(self):
		dev = register_device(
			fcm_token="inbox-test-token",
			device_id="inbox-dev-1",
			platform="Android",
			language="ar",
		)
		inbox = frappe.get_doc(
			{
				"doctype": "FCM Inbox",
				"fcm_app": "Test Customer App",
				"user": frappe.session.user,
				"fcm_device": dev["device_name"],
				"device_id": "inbox-dev-1",
				"title_en": "Order Ready",
				"body_en": "Your order is ready",
				"title_ar": "الطلب جاهز",
				"body_ar": "طلبك جاهز للاستلام",
				"action_type": "Custom Route",
				"custom_route": "/orders/1",
				"sent_at": "2026-12-13 12:00:00",
				"is_read": 0,
			}
		).insert(ignore_permissions=True)

		res = get_notifications(language="ar", fcm_app="Test Customer App")
		self.assertGreaterEqual(res["unread_count"], 1)
		matching = [item for item in res["items"] if item["id"] == inbox.name]
		self.assertEqual(len(matching), 1)
		self.assertEqual(matching[0]["title"], "الطلب جاهز")

		mark_res = mark_as_read(inbox_id=inbox.name)
		self.assertTrue(mark_res["is_read"])

	def test_sender_with_mocked_firebase(self):
		from next_fcm.services.sender import send_to_devices

		dev = register_device(
			fcm_token="mock-send-token-1",
			device_id="mock-dev-1",
			platform="Android",
			language="en",
		)
		device_row = frappe.get_doc("FCM Device", dev["device_name"]).as_dict()
		fake_response = MagicMock(success=True, message_id="projects/test/messages/1", exception=None)
		fake_batch = MagicMock(responses=[fake_response])

		with patch("next_fcm.services.sender.get_firebase_app", return_value=MagicMock()), patch(
			"firebase_admin.messaging.send_each_for_multicast", return_value=fake_batch
		):
			log_doc = send_to_devices(
				devices=[device_row],
				payload={"title_en": "Test", "body_en": "Body"},
				fcm_app="Test Customer App",
				source_type="Test",
			)

		self.assertEqual(log_doc.status, "Success")
		self.assertEqual(log_doc.success_count, 1)
		self.assertEqual(log_doc.failure_count, 0)

	def test_explicit_user_binding_and_device_scoped_inbox(self):
		anon = register_device(
			fcm_token="shared-token-anon",
			device_id="shared-dev-anon",
			platform="Android",
			language="en",
			user="",
		)
		self.assertIsNone(anon["user"])

		bound = register_device(
			fcm_token="shared-token-bound",
			device_id="shared-dev-bound",
			platform="Android",
			language="en",
			user="Administrator",
		)
		self.assertEqual(bound["user"], "Administrator")

		inbox = frappe.get_doc(
			{
				"doctype": "FCM Inbox",
				"fcm_app": "Test Customer App",
				"user": "Administrator",
				"fcm_device": bound["device_name"],
				"device_id": "shared-dev-bound",
				"title_en": "Shared Token Alert",
				"body_en": "Scoped by device_id and fcm_token",
				"sent_at": "2026-12-15 10:00:00",
				"is_read": 0,
			}
		).insert(ignore_permissions=True)

		res = get_notifications(
			device_id="shared-dev-bound",
			fcm_token="shared-token-bound",
			language="en",
		)
		self.assertTrue(any(item["id"] == inbox.name for item in res["items"]))

		unreg = unregister_device(
			fcm_token="shared-token-bound",
			device_id="shared-dev-bound",
			clear_user=1,
		)
		self.assertEqual(unreg["status"], "success")
		self.assertIsNone(frappe.db.get_value("FCM Device", bound["device_name"], "user"))

	def test_per_app_broadcast_route_policies(self):
		app_doc = frappe.get_doc("FCM App", "Test Customer App")

		# 1. Allow All DocTypes (default, e.g. official session-cookie apps)
		app_doc.broadcast_route_policy = "Allow All DocTypes"
		app_doc.broadcast_policy_doctypes = []
		app_doc.save(ignore_permissions=True)

		notif = frappe.get_doc(
			{
				"doctype": "FCM Notification",
				"title": "Session App Broadcast",
				"fcm_app": "Test Customer App",
				"target_mode": "All Active Devices",
				"title_en": "Record Updated",
				"body_en": "Tap to view",
				"action_type": "DocType Record",
				"route_doctype": "User",
				"route_docname": "Administrator",
			}
		)
		notif.validate()

		# 2. Block Listed DocTypes
		app_doc.broadcast_route_policy = "Block Listed DocTypes"
		app_doc.set("broadcast_policy_doctypes", [{"document_type": "User"}])
		app_doc.save(ignore_permissions=True)

		with self.assertRaises(frappe.ValidationError):
			notif.validate()

		notif.route_doctype = "FCM Topic"
		notif.validate()

		# 3. Allow Only Listed DocTypes
		app_doc.broadcast_route_policy = "Allow Only Listed DocTypes"
		app_doc.set("broadcast_policy_doctypes", [{"document_type": "FCM Topic"}])
		app_doc.save(ignore_permissions=True)

		notif.route_doctype = "FCM Topic"
		notif.validate()

		notif.route_doctype = "User"
		with self.assertRaises(frappe.ValidationError):
			notif.validate()

	def test_api_errors_logged_in_fcm_log(self):
		with self.assertRaises(frappe.ValidationError):
			register_device(
				fcm_token="err-token-1234567890abcdef",
				device_id="err-dev-1",
				fcm_app="NonExistentApp",
			)

		logs = frappe.get_all(
			"FCM Log",
			filters={"source_type": "API Call", "status": "Failed"},
			fields=["name", "fcm_app", "error_summary", "target_summary"],
			order_by="creation desc",
			limit=5,
		)
		self.assertTrue(
			any("NonExistentApp" in (row.error_summary or "") for row in logs),
			"Expected failed register_device call to be logged in FCM Log",
		)
