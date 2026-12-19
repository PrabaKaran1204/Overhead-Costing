"""The install-time demo loader only runs on a fresh site and can be switched off."""

import os
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from overhead_costing.setup import demo, install


class TestDemoOnInstall(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		# get_demo_skip_reason always skips during tests; switch that off to reach the other checks
		self.in_test = frappe.flags.in_test
		frappe.flags.in_test = False

	def tearDown(self):
		frappe.flags.in_test = self.in_test

	def test_skips_when_running_tests(self):
		frappe.flags.in_test = True
		self.assertEqual(install.get_demo_skip_reason(), "running tests")

	def test_skips_when_site_config_opts_out(self):
		with patch.dict(frappe.local.conf, {install.SKIP_DEMO_CONFIG_KEY: 1}):
			self.assertIn(install.SKIP_DEMO_CONFIG_KEY, install.get_demo_skip_reason())

	def test_skips_when_env_var_opts_out(self):
		with patch.dict(os.environ, {install.SKIP_DEMO_ENV_VAR: "1"}):
			self.assertIn(install.SKIP_DEMO_ENV_VAR, install.get_demo_skip_reason())

	def test_skips_when_another_company_exists(self):
		other = frappe.get_all("Company", filters={"name": ["!=", demo.COMPANY]}, pluck="name", limit=1)
		if not other:
			other = [demo.ensure_company("_Test Overhead Install Co", "_TOI")]
		self.assertIn(other[0], install.get_demo_skip_reason())

	def test_loads_when_only_the_demo_company_exists(self):
		with patch.object(frappe, "get_all", return_value=[]):
			self.assertIsNone(install.get_demo_skip_reason())

	def test_skipped_install_changes_nothing(self):
		with (
			patch.object(install, "get_demo_skip_reason", return_value="test"),
			patch.object(demo, "setup_masters") as setup_masters,
			patch.object(demo, "load_month1") as load_month1,
		):
			install.after_install()
		setup_masters.assert_not_called()
		load_month1.assert_not_called()
