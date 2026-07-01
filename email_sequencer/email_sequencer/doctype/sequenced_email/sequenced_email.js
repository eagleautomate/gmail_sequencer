// Copyright (c) 2026, Anyway Labs and contributors
// For license information, please see license.txt

frappe.ui.form.on("Sequenced Email", {
	refresh(frm) {
		if (frm.is_new()) {
			return;
		}

		const status = frm.doc.status;

		if (status === "Draft" || status === "Paused") {
			frm.add_custom_button(__("Activate"), () => call_and_reload(frm, "activate"));
		}
		if (status === "Active") {
			frm.add_custom_button(__("Pause"), () => call_and_reload(frm, "pause"));
		}
		if (status === "Paused") {
			frm.add_custom_button(__("Resume"), () => call_and_reload(frm, "resume"));
		}

		frm.add_custom_button(
			__("Preview Next Message"),
			() => {
				frm.call({
					doc: frm.doc,
					method: "preview_next_message",
					freeze: true,
					freeze_message: __("Generating..."),
				}).then((r) => {
					const m = r.message || {};
					frappe.msgprint({
						title: __("Preview"),
						message: `<b>${frappe.utils.escape_html(m.subject || "(no subject)")}</b>
							<hr>
							<div style="white-space: pre-wrap">${frappe.utils.escape_html(m.body || "")}</div>`,
						indicator: "blue",
					});
				});
			},
			__("Actions")
		);

		frm.add_custom_button(
			__("Send Test To Me"),
			() => {
				frappe.prompt(
					[
						{
							fieldname: "to",
							label: __("Send to"),
							fieldtype: "Data",
							options: "Email",
							reqd: 1,
							default: frappe.session.user_email,
						},
					],
					(values) => {
						frm.call({
							doc: frm.doc,
							method: "send_test_to_me",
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
					__("Send Test"),
					__("Send")
				);
			},
			__("Actions")
		);
	},
});

function call_and_reload(frm, method) {
	frm.call({ doc: frm.doc, method, freeze: true }).then(() => frm.reload_doc());
}
