// Copyright (c) 2026, PrabaKaran1204 and contributors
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

		set_absorption_formatter(frm);
		const nothing_to_cost =
			!frm.doc.production_runs?.length &&
			!(frm.doc.overhead_expenses || []).some((row) => flt(row.pool_amount));
		if (frm.doc.overhead_expenses?.length && nothing_to_cost && frm.doc.docstatus === 0) {
			frm.dashboard.set_headline_alert(
				`<span class="indicator orange">${__(
					"Nothing to cost: no Manufacture Stock Entries and no overhead in this period"
				)}</span>`
			);
		} else if (frm.doc.overhead_expenses?.length) {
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

// Absorption % is undefined for a run that carried no standard overhead (Month 1). The Percent column
// stores 0 (NOT NULL), so show it blank instead of a misleading "0%". Grid rows format with their own
// docfield copies, so the formatter goes on the base docfield (like frm.set_indicator_formatter) and
// on any copy made before this ran.
function set_absorption_formatter(frm) {
	const doctype = "ACR Production Run";
	const formatter = (value, field, options, doc) =>
		doc && doc.doctype === doctype && !flt(doc.standard_overhead)
			? `<span class="text-muted"></span>`
			: frappe.form.get_formatter(field.fieldtype)(value, field, options, doc);

	const docfields = [frappe.meta.docfield_map[doctype]?.absorption_pct];
	Object.values(frappe.meta.docfield_copy[doctype] || {}).forEach((copy) =>
		docfields.push(copy.absorption_pct)
	);
	let changed = false;
	docfields.filter(Boolean).forEach((df) => {
		if (df.formatter !== formatter && !df._blank_without_standard) {
			df.formatter = formatter;
			df._blank_without_standard = true;
			changed = true;
		}
	});
	// rows were already drawn by the time the refresh event runs
	if (changed) frm.refresh_field("production_runs");
}

function run_step(frm, method) {
	frm.call({
		doc: frm.doc,
		method: method,
		freeze: true,
		freeze_message:
			method === "fetch_records" ? __("Fetching records...") : __("Allocating overhead..."),
	}).then(() => frm.refresh());
}
