// Copyright (c) 2026, PrabaKaran1204 and contributors
// For license information, please see license.txt

frappe.ui.form.on("Overhead Expense Type", {
	setup(frm) {
		["expense_account", "absorption_account"].forEach((field) => {
			frm.set_query(field, () => ({
				filters: {
					company: frm.doc.company,
					is_group: 0,
					account_type: ["!=", "Stock"],
				},
			}));
		});
	},
});
