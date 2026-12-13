# Next FCM (`next_fcm`)

A complete **Frappe / ERPNext** custom app for sending mobile push notifications through **Firebase Cloud Messaging (FCM HTTP v1)** using one or multiple Firebase projects (`Service Account JSON`).

Compatible with **Frappe / ERPNext v14, v15, and v16**.

---

## Features

- **Multiple Firebase Projects (`FCM App`)**: Upload any number of Firebase Admin SDK `.json` files (e.g. `Customer App`, `Driver App`, `Staff App`). Credentials are validated and stored encrypted in Frappe's database (`Password` field).
- **Global Controls (`FCM Settings`)**: Master enable/disable switch, default FCM app, batch size (up to 500), **Dry Run / Test Mode**, invalid token auto-cleanup (`UNREGISTERED`), guest binding toggle, and log/inbox retention days.
- **Device Registry (`FCM Device`) & User Custom Fields**:
  - Auto-adds `fcm_device_token`, `fcm_enabled`, `fcm_language`, `fcm_platform`, and `fcm_last_token_updated` to `User` on install/migrate.
  - Supports multi-device registration per user and **Dynamic Linking** to any DocType (`Customer`, `Driver`, `Employee`, `Supplier`, etc.).
- **Unified Targeting (`FCM Notification`)**:
  - Target `Audience List` (mix `User`, `Role`, `Customer Group`, `Dynamic DocType`, or `Specific Device` in one child table with automatic token deduplication), `All Active Devices`, or `FCM Topic`.
  - Bilingual content (`EN` & `AR`), rich images, silent/data-only push, and structured **on-click deep-link routing** (`DocType Record`, `Custom Route`, `External URL`, `Extra JSON`).
  - **Immediate, Scheduled Once, or Recurring** (Hourly, Every N Hours, Daily, Weekly e.g. every Thursday, Monthly, Custom Cron) + **Preview Audience**, **Resend**, and **Pause/Resume** buttons.
- **Dynamic DocType Event Rules (`FCM Event Rule`)**:
  - Trigger push notifications on `After Insert`, `On Update`, `On Submit`, `On Cancel`, `On Trash`, `Value Change`, or `Workflow State Change` on **any** DocType.
  - Use Jinja2 templates (`{{ doc.name }}`, `{{ doc.customer_name }}`), Python conditions, and pick the recipient field directly from the triggered document (e.g. `customer`, `driver`, `owner`).
- **FCM Topics (`FCM Topic`)**: Client or server-managed topic subscriptions with optional environment `topic_prefix` (`test_`, `prod_`) and auto-subscribe on registration.
- **Delivery Audit (`FCM Log`) & In-App History (`FCM Inbox`)**:
  - Full delivery counts, payload snapshots, per-device failure details, **Resend Failed Devices** button, and mobile inbox APIs (`get_notifications`, `mark_as_read`, `mark_all_as_read`).

---

## Server Prerequisites & Dependencies

### System Requirements
- **Frappe / ERPNext**: `v14`, `v15`, or `v16`
- **Python**: `>= 3.10`
- **Background Workers & Scheduler**: Active Redis queue + Frappe worker & scheduler processes (`bench enable-scheduler`)
- **HTTPS Domain**: Recommended for rich notification `image` URLs so Firebase & mobile OSes can fetch attached images.

### Python Dependencies
Declared in `pyproject.toml` and installed automatically by `bench get-app` / `bench setup requirements`:
- `firebase-admin >= 6.0.0` (includes `google-auth`, `requests`, and FCM HTTP v1 support)
- `croniter` (bundled with Frappe; used for `Custom Cron` recurring schedules)

---

## Installation on Any Server

Run these commands inside your `frappe-bench` directory (e.g. `/home/frappe/frappe-bench`):

```bash
# 1. Fetch the app from GitHub
bench get-app https://github.com/Abdulrhman-Khaled/next_fcm.git --branch master

# 2. Ensure Python dependencies (firebase-admin) are installed in the bench env
bench setup requirements

# 3. Install the app on your site (creates DocTypes + User custom fields)
bench --site your-site.com install-app next_fcm

# 4. Build desk assets & enable background scheduler
bench build --app next_fcm
bench --site your-site.com enable-scheduler

# 5. Restart bench / supervisor workers
bench restart
```

### Upgrading / Pulling Updates Later

```bash
cd /home/frappe/frappe-bench
git -C apps/next_fcm pull --ff-only origin master
bench setup requirements
bench --site your-site.com migrate
bench build --app next_fcm
bench restart
```

> **Note:** This repository also includes `.github/workflows/deploy-test.yml` to automatically pull `master`, run `bench build --app next_fcm`, and run `bench restart` on your test server on every push. Configure GitHub Secrets `TEST_SSH_HOST`, `TEST_SSH_USER`, `TEST_SSH_KEY`, and optionally `TEST_SSH_PORT` and `TEST_BENCH_PATH`.

---

## Firebase Setup & Configuration

### 1. Generate a Firebase Service Account JSON
1. Open the [Firebase Console](https://console.firebase.google.com/) and select your project.
2. Go to **Project Settings** (gear icon) → **Service accounts**.
3. Click **Generate new private key** and download the `.json` file.

### 2. Configure `FCM App` in ERPNext
1. Open the **Next Fcm** workspace in ERPNext → **FCM App** → **New**.
2. Enter an **App Name** (e.g. `Customer App`).
3. Upload the `.json` file in **Service Account JSON File** (or paste its contents into **Service Account JSON**).
4. Save — **Firebase Project ID** is auto-extracted and **Credentials Status** becomes `Configured`.
5. Click **Test Connection** to verify Firebase authentication (optionally pass a device token to send a test push).
6. Repeat for any additional Firebase projects (e.g. `Driver App`).

### 3. Configure `FCM Settings`
Open **FCM Settings** to configure:
- **Enable FCM Service**: Master toggle.
- **Default FCM App**: Fallback app when `fcm_app` is omitted in API requests.
- **Batch Size**: Default `500` (Firebase multicast maximum).
- **Dry Run / Test Mode**: Enable on staging/test servers to validate pushes with Firebase without alerting real devices.
- **Allow Guest Reference Binding**: Keep `0` if only logged-in sessions can link devices to `Customer`/`Driver`; enable `1` if your mobile app authenticates externally before calling `register_device` as Guest.
- **Enable In-App Notification Inbox**: Stores delivered pushes in `FCM Inbox`.

---

## Setting Up Event Notifications (`FCM Event Rule`)

Example: Notify a **Customer** whenever a **Sales Invoice** is submitted:
1. Go to **FCM Event Rule** → **New**.
2. **Document Type**: `Sales Invoice` | **Event**: `On Submit`.
3. **Recipient Source**: `Field on Document` → **Recipient Field**: `customer`.
4. **Title (EN)**: `Invoice {{ doc.name }} Confirmed`
5. **Body (EN)**: `Your invoice for {{ doc.grand_total }} has been issued.`
6. **Title (AR)**: `تم تأكيد الفاتورة {{ doc.name }}`
7. **Body (AR)**: `تم إصدار فاتورتك بمبلغ {{ doc.grand_total }}.`
8. Check **Route to Triggered Document** so tapping the notification sends `route_doctype = "Sales Invoice"` and `route_docname = doc.name` to the mobile app.

---

## REST API Reference (For Mobile Apps)

### 1. Register / Refresh Device Token
`POST /api/method/next_fcm.api.v1.register_device` (`allow_guest=True`)

```json
{
  "fcm_token": "eX7aB9cD...firebase_token...",
  "device_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "fcm_app": "Customer App",
  "platform": "Android",
  "language": "ar",
  "device_model": "Samsung Galaxy S24",
  "os_version": "Android 14",
  "app_version": "1.2.0",
  "reference_doctype": "Customer",
  "reference_name": "CUST-00042",
  "topics": ["all_users", "offers_ar"]
}
```

### 2. Unregister Device (On Logout)
`POST /api/method/next_fcm.api.v1.unregister_device`

```json
{
  "fcm_token": "eX7aB9cD...firebase_token...",
  "device_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"
}
```

### 3. Subscribe / Unsubscribe Topics
`POST /api/method/next_fcm.api.v1.manage_topic_subscription`

```json
{
  "fcm_token": "eX7aB9cD...firebase_token...",
  "subscribe": ["flash_sales", "offers_ar"],
  "unsubscribe": ["offers_en"]
}
```

### 4. Get In-App Notification Inbox
`GET /api/method/next_fcm.api.v1.get_notifications?limit=20&offset=0&language=ar`

*(For Guest sessions, also pass `device_id` and `fcm_token`.)*

### 5. Mark Notification Read / Mark All Read
`POST /api/method/next_fcm.api.v1.mark_as_read`

```json
{
  "inbox_id": "FCM-INB-00001",
  "device_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "fcm_token": "eX7aB9cD...firebase_token..."
}
```

`POST /api/method/next_fcm.api.v1.mark_all_as_read`

### 6. Send Notification Programmatically (System Manager / Server Script)
`POST /api/method/next_fcm.api.v1.send_notification`

```json
{
  "reference_doctype": "Customer",
  "reference_name": "CUST-00042",
  "title_en": "Order Shipped",
  "body_en": "Your order is on the way!",
  "title_ar": "تم شحن الطلب",
  "body_ar": "طلبك في الطريق إليك!",
  "action_type": "DocType Record",
  "route_doctype": "Delivery Note",
  "route_docname": "MAT-DN-2026-00001"
}
```

---

## Standard Mobile FCM Payload

All push notifications include a standardized `data` dictionary so your mobile app needs only one navigation handler:

```json
{
  "notification_log_id": "FCM-LOG-00015",
  "action_type": "DocType Record",
  "route_doctype": "Sales Invoice",
  "route_docname": "ACC-SINV-2026-00012",
  "route": "",
  "url": "",
  "click_action": "FLUTTER_NOTIFICATION_CLICK"
}
```

---

## License

MIT
