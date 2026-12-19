import os

import click
import frappe
from frappe.utils import cint

SKIP_DEMO_CONFIG_KEY = "overhead_costing_skip_demo"
SKIP_DEMO_ENV_VAR = "OVERHEAD_COSTING_SKIP_DEMO"
MANUAL_COMMANDS = (
	"    bench --site {site} execute overhead_costing.setup.demo.setup_masters\n"
	"    bench --site {site} execute overhead_costing.setup.demo.load_month1"
)


def after_install():
	"""Load the assignment's masters and Month 1 data when the app is installed on a fresh site.

	Month 2 and both Actual Cost Runs are left to the user: Month 2 Stock Entries take their
	standard overhead from the submitted Month 1 ACR, so they cannot exist before it.

	The demo never touches a site that already holds another company's data. A failure here is
	logged but does not fail the app install: the DocTypes and hooks are already in place, and the
	demo can be loaded later with the manual commands.
	"""
	site = frappe.local.site
	skip_reason = get_demo_skip_reason()
	if skip_reason:
		click.secho(f"Overhead Costing: demo data not loaded ({skip_reason}).", fg="yellow")
		click.echo("To load it manually:\n" + MANUAL_COMMANDS.format(site=site))
		return

	from frappe.utils.fixtures import sync_fixtures

	from overhead_costing.setup import demo

	# The installer has already committed the app registration. Commit the rest of the install
	# (patch log, portal menu) so that a demo failure can be rolled back on its own.
	frappe.db.commit()  # nosemgrep

	click.echo("Overhead Costing: loading demo masters and Month 1 data...")
	# Load the demo as a normal session would: frappe skips cache clearing while in_install is set,
	# and the demo runs the setup wizard and creates ordinary transactions.
	in_install, frappe.flags.in_install = frappe.flags.in_install, False
	try:
		# install_app syncs fixtures only after after_install, but the Stock Entry Custom Fields
		# must exist before the Manufacture entries are saved. Re-syncing later is harmless.
		sync_fixtures("overhead_costing")
		demo.setup_masters()
		month1 = demo.load_month1()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="Overhead Costing: demo data could not be loaded on install")
		click.secho(
			"Overhead Costing: the app is installed, but loading the demo data failed. "
			"See the Error Log for the traceback, then run:",
			fg="red",
		)
		click.echo(MANUAL_COMMANDS.format(site=site))
		return
	finally:
		frappe.flags.in_install = in_install

	click.secho(
		"Overhead Costing: demo loaded for {}: {} Month 1 Manufacture entries, overhead journal {}.".format(
			demo.COMPANY, len(month1["stock_entries"]), month1["overhead_journal"]
		),
		fg="green",
	)


def get_demo_skip_reason():
	"""Why the demo must not be auto-loaded on this site, or None when it is safe to load it."""
	from overhead_costing.setup.demo import COMPANY

	if cint(frappe.conf.get(SKIP_DEMO_CONFIG_KEY)):
		return f"site config '{SKIP_DEMO_CONFIG_KEY}' is set"
	if cint(os.environ.get(SKIP_DEMO_ENV_VAR)):
		return f"environment variable {SKIP_DEMO_ENV_VAR} is set"
	if frappe.flags.in_test:
		return "running tests"

	# a site with any other company holds someone's data: never add a demo company next to it
	other_companies = frappe.get_all("Company", filters={"name": ["!=", COMPANY]}, pluck="name", limit=3)
	if other_companies:
		return "the site already has other companies: {}".format(", ".join(other_companies))
	return None


def before_tests():
	"""Complete ERPNext's setup wizard on a fresh test site (no-op once a Company exists).

	The tests create their own company and do not depend on the demo data.
	"""
	if frappe.db.a_row_exists("Company"):
		return

	from erpnext.setup.utils import before_tests as erpnext_before_tests

	erpnext_before_tests()
