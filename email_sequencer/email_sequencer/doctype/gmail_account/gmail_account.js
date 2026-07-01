// Copyright (c) 2026, Anyway Labs and contributors
// For license information, please see license.txt

frappe.ui.form.on("Gmail Account", {
	refresh(frm) {
		if (frm.is_new()) {
			return;
		}

		frm.add_custom_button(__("Authorize with Google"), () => {
			frm.call({
				doc: frm.doc,
				method: "get_authorization_url",
				freeze: true,
			}).then((r) => {
				if (r.message) {
					// Open Google's consent screen in a new tab.
					window.open(r.message, "_blank");
					frappe.show_alert({
						message: __("Complete consent in the new tab, then reload."),
						indicator: "blue",
					});
				}
			});
		});

		frm.add_custom_button(__("Send Test Email"), () => {
			frappe.prompt(
				[
					{
						fieldname: "to",
						label: __("Send to"),
						fieldtype: "Data",
						options: "Email",
						reqd: 1,
					},
				],
				(values) => {
					frm.call({
						doc: frm.doc,
						method: "send_test_email",
						args: { to: values.to },
						freeze: true,
						freeze_message: __("Sending..."),
					}).then((r) => {
						const res = r.message || {};
						frappe.msgprint({
							title: res.ok ? __("Sent") : __("Failed"),
							message: frappe.utils.escape_html(res.message || ""),
							indicator: res.ok ? "green" : "red",
						});
					});
				},
				__("Send Test Email"),
				__("Send")
			);
		});

		if (!frm.doc.refresh_token) {
			frm.dashboard.set_headline(
				__("This account is not authorized yet. Click 'Authorize with Google'.")
			);
		}
	},
});
