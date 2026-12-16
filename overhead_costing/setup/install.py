import frappe


def before_tests():
	"""Complete ERPNext's setup wizard on a fresh test site (no-op once a Company exists).

	The tests create their own company and do not depend on the demo data.
	"""
	if frappe.db.a_row_exists("Company"):
		return

	from erpnext.setup.utils import before_tests as erpnext_before_tests

	erpnext_before_tests()
