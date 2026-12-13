app_name = "next_fcm"
app_title = "Next Fcm"
app_publisher = "BODYKH"
app_description = "ErpNext custom app tp preform mobile app notifications through FCM"
app_email = "abdulrhmankhaled07@gmail.com"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "next_fcm",
# 		"logo": "/assets/next_fcm/logo.png",
# 		"title": "Next Fcm",
# 		"route": "/next_fcm",
# 		"has_permission": "next_fcm.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/next_fcm/css/next_fcm.css"
# app_include_js = "/assets/next_fcm/js/next_fcm.js"

# include js, css files in header of web template
# web_include_css = "/assets/next_fcm/css/next_fcm.css"
# web_include_js = "/assets/next_fcm/js/next_fcm.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "next_fcm/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "next_fcm/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "next_fcm.utils.jinja_methods",
# 	"filters": "next_fcm.utils.jinja_filters"
# }

# Installation
# ------------

after_install = "next_fcm.install.after_install"
after_migrate = ["next_fcm.install.after_migrate"]

# Uninstallation
# ------------

before_uninstall = "next_fcm.install.before_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "next_fcm.utils.before_app_install"
# after_app_install = "next_fcm.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "next_fcm.utils.before_app_uninstall"
# after_app_uninstall = "next_fcm.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "next_fcm.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"*": {
		"after_insert": "next_fcm.services.event_handler.handle_doc_event",
		"on_update": "next_fcm.services.event_handler.handle_doc_event",
		"on_submit": "next_fcm.services.event_handler.handle_doc_event",
		"on_cancel": "next_fcm.services.event_handler.handle_doc_event",
		"on_trash": "next_fcm.services.event_handler.handle_doc_event",
	}
}

# Scheduled Tasks
# ---------------

scheduler_events = {
	"cron": {
		"* * * * *": [
			"next_fcm.tasks.scheduler.process_scheduled_notifications",
		]
	}
}

# Testing
# -------

# before_tests = "next_fcm.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "next_fcm.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "next_fcm.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["next_fcm.utils.before_request"]
# after_request = ["next_fcm.utils.after_request"]

# Job Events
# ----------
# before_job = ["next_fcm.utils.before_job"]
# after_job = ["next_fcm.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"next_fcm.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

default_log_clearing_doctypes = {
	"FCM Log": 60,
	"FCM Inbox": 90,
}

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

