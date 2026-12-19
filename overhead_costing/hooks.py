app_name = "overhead_costing"
app_title = "Overhead Costing"
app_publisher = "PrabaKaran1204"
app_description = "Month-end Actual Cost Run, standard overhead costing on Manufacture Stock Entries and month-end true-up for ERPNext v15"
app_email = "prabakaran12042002@gmail.com"
app_license = "mit"

# Apps
# ------------------

required_apps = ["erpnext"]

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "overhead_costing",
# 		"logo": "/assets/overhead_costing/logo.png",
# 		"title": "Overhead Costing",
# 		"route": "/overhead_costing",
# 		"has_permission": "overhead_costing.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/overhead_costing/css/overhead_costing.css"
# app_include_js = "/assets/overhead_costing/js/overhead_costing.js"

# include js, css files in header of web template
# web_include_css = "/assets/overhead_costing/css/overhead_costing.css"
# web_include_js = "/assets/overhead_costing/js/overhead_costing.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "overhead_costing/public/scss/website"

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
# app_include_icons = "overhead_costing/public/icons.svg"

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
# 	"methods": "overhead_costing.utils.jinja_methods",
# 	"filters": "overhead_costing.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "overhead_costing.install.before_install"
after_install = "overhead_costing.setup.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "overhead_costing.uninstall.before_uninstall"
# after_uninstall = "overhead_costing.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "overhead_costing.utils.before_app_install"
# after_app_install = "overhead_costing.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "overhead_costing.utils.before_app_uninstall"
# after_app_uninstall = "overhead_costing.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "overhead_costing.build.after_build"

# To hook into the build process of other apps
# The list of apps being built is passed as an argument

# after_app_build = "overhead_costing.build.after_app_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "overhead_costing.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# route: ["List", "ToDo"], "/desk/docs/some/page", or "https://example.com"
# awesomebar_search = ["overhead_costing.search.awesomebar_results"]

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

doctype_js = {"Stock Entry": "public/js/stock_entry.js"}

doc_events = {
	"Stock Entry": {
		"onload": "overhead_costing.overhead_costing.stock_entry.set_no_standard_onload",
		"before_validate": "overhead_costing.overhead_costing.stock_entry.apply_standard_overhead",
		"before_submit": "overhead_costing.overhead_costing.stock_entry.validate_period_not_costed",
	},
}

fixtures = [
	{"dt": "Custom Field", "filters": [["module", "=", "Overhead Costing"]]},
]

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"overhead_costing.tasks.all"
# 	],
# 	"daily": [
# 		"overhead_costing.tasks.daily"
# 	],
# 	"hourly": [
# 		"overhead_costing.tasks.hourly"
# 	],
# 	"weekly": [
# 		"overhead_costing.tasks.weekly"
# 	],
# 	"monthly": [
# 		"overhead_costing.tasks.monthly"
# 	],
# }

# Testing
# -------

before_tests = "overhead_costing.setup.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "overhead_costing.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "overhead_costing.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["overhead_costing.utils.before_request"]
# after_request = ["overhead_costing.utils.after_request"]

# Job Events
# ----------
# before_job = ["overhead_costing.utils.before_job"]
# after_job = ["overhead_costing.utils.after_job"]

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
# 	"overhead_costing.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []
