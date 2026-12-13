frappe.ui.form.on("FCM App", {
	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("Test Connection"), () => {
				const dialog = new frappe.ui.Dialog({
					title: __("Test Firebase Connection"),
					fields: [
						{
							fieldname: "test_token",
							fieldtype: "Small Text",
							label: __("Optional Test Device Token"),
							description: __(
								"Leave blank to verify credentials only, or enter an FCM token to send a test push."
							),
						},
						{
							fieldname: "dry_run",
							fieldtype: "Check",
							label: __("Dry Run (Validate without delivering)"),
							default: 0,
						},
					],
					primary_action_label: __("Run Test"),
					primary_action(values) {
						frappe.call({
							method: "next_fcm.next_fcm.doctype.fcm_app.fcm_app.test_connection",
							args: {
								fcm_app: frm.doc.name,
								test_token: values.test_token,
								dry_run: values.dry_run,
							},
							freeze: true,
							callback(r) {
								dialog.hide();
								if (r.message) {
									frappe.msgprint({
										title: __("Firebase Connection OK"),
										message: r.message.message,
										indicator: "green",
									});
									frm.reload_doc();
								}
							},
						});
					},
				});
				dialog.show();
			});
		}
	},
});
