frappe.ui.form.on("FCM Log", {
	refresh(frm) {
		if (frm.doc.failure_count > 0 && frm.doc.details && frm.doc.details.length) {
			frm.add_custom_button(__("Resend Failed Devices"), () => {
				frappe.call({
					method: "next_fcm.next_fcm.doctype.fcm_log.fcm_log.resend_failed",
					args: { log_name: frm.doc.name },
					freeze: true,
					callback(r) {
						if (r.message) {
							frappe.show_alert({
								message: __("Queued resend for {0} active device(s).", [
									r.message.device_count,
								]),
								indicator: "green",
							});
						}
					},
				});
			});
		}
	},
});
