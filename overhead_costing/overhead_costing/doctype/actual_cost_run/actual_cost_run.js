// Copyright (c) 2026, prabakaran-fin and contributors
// For license information, please see license.txt

frappe.ui.form.on("Actual Cost Run", {
	setup(frm) {
		frm.set_query("fg_adjustment_account", () => ({
			filters: {
				company: frm.doc.company,
				is_group: 0,
				root_type: "Asset",
				account_type: ["!=", "Stock"],
			},
		}));
		frm.set_query("cost_center", () => ({
			filters: { company: frm.doc.company, is_group: 0 },
		}));
	},

	onload(frm) {
		if (frm.is_new() && !frm.doc.company) {
			frm.set_value("company", frappe.defaults.get_user_default("Company"));
		}
	},

	refresh(frm) {
		if (frm.doc.docstatus === 0 && !frm.is_new()) {
			frm.add_custom_button(__("Fetch Records"), () => run_step(frm, "fetch_records"));
			if (frm.doc.overhead_expenses?.length) {
				frm.add_custom_button(__("Run Actual Cost"), () =>
					run_step(frm, "run_actual_cost")
				);
			}
		}

		if (frm.doc.journal_entry) {
			frm.add_custom_button(
				__("Journal Entry"),
				() => frappe.set_route("Form", "Journal Entry", frm.doc.journal_entry),
				__("View")
			);
		}
		if (frm.doc.docstatus === 1) {
			frm.add_custom_button(
				__("Standard Overhead Rates"),
				() =>
					frappe.set_route("List", "Standard Overhead Rate", {
						source_acr: frm.doc.name,
					}),
				__("View")
			);
		}

		if (frm.doc.overhead_expenses?.length) {
			frm.dashboard.set_headline_alert(
				frm.doc.allocation_ok
					? `<span class="indicator green">${__(
							"OK: allocated overhead equals the pool"
					  )}</span>`
					: `<span class="indicator orange">${__(
							"Allocation pending: click Run Actual Cost"
					  )}</span>`
			);
		}
	},

	company(frm) {
		frm.set_value("fg_adjustment_account", null);
		frm.set_value("cost_center", null);
	},
});

function run_step(frm, method) {
	frm.call({
		doc: frm.doc,
		method: method,
		freeze: true,
		freeze_message:
			method === "fetch_records" ? __("Fetching records...") : __("Allocating overhead..."),
	}).then(() => frm.refresh());
}
