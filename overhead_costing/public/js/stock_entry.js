// Copyright (c) 2026, prabakaran-fin and contributors
// For license information, please see license.txt

// Persistent warning for a Manufacture entry that carries no standard overhead. The server sets
// __onload.overhead_costing_no_standard_item (stock_entry.py) on load and on every save.
frappe.ui.form.on("Stock Entry", {
	refresh(frm) {
		const item_code = frm.doc.__onload?.overhead_costing_no_standard_item;
		if (item_code && frm.doc.purpose === "Manufacture" && frm.doc.docstatus < 2) {
			const message =
				frm.doc.docstatus === 0
					? __(
							"No standard overhead rate exists yet for {0}. This entry is valued at material cost only; the next Actual Cost Run will allocate its actual overhead.",
							[`<b>${frappe.utils.escape_html(item_code)}</b>`]
					  )
					: __(
							"Posted without standard overhead: no standard rate existed for {0}. The next Actual Cost Run allocates its actual overhead.",
							[`<b>${frappe.utils.escape_html(item_code)}</b>`]
					  );
			frm.dashboard.set_headline_alert(message, "orange");
			frm._overhead_no_standard_shown = true;
		} else if (frm._overhead_no_standard_shown) {
			// clear only the headline this script set, e.g. after a save that found a rate
			frm.dashboard.clear_headline();
			frm._overhead_no_standard_shown = false;
		}
	},
});
