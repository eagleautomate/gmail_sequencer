// Copyright (c) 2026, Anyway Labs and contributors
// For license information, please see license.txt

frappe.ui.form.on("LLM Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Test Connection"), () => {
			frm.call({
				doc: frm.doc,
				method: "test_connection",
				freeze: true,
				freeze_message: __("Contacting the model..."),
			}).then((r) => {
				const res = r.message || {};
				if (res.ok) {
					frappe.msgprint({
						title: __("Success"),
						message: frappe.utils.escape_html(res.message || ""),
						indicator: "green",
					});
				} else {
					frappe.msgprint({
						title: __("Connection Failed"),
						message: frappe.utils.escape_html(res.message || __("Unknown error")),
						indicator: "red",
					});
				}
			});
		});
	},
});
