frappe.ui.form.on("FCM Notification", {
	setup(frm) {
		frm.set_query("topic", () => ({
			filters: {
				fcm_app: frm.doc.fcm_app || "",
				enabled: 1,
			},
		}));
	},

	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("Preview Audience"), () => {
				frappe.call({
					method: "next_fcm.next_fcm.doctype.fcm_notification.fcm_notification.preview_audience",
					args: { notification_name: frm.doc.name },
					freeze: true,
					callback(r) {
						const res = r.message;
						if (!res) return;
						if (res.mode === "Topic") {
							frappe.msgprint(__("Will broadcast to Firebase topic: <b>{0}</b>", [res.topic]));
						} else {
							frappe.msgprint(
								__("Matched <b>{0}</b> active device(s): {1} AR, {2} EN.", [
									res.total,
									res.ar_count,
									res.en_count,
								])
							);
						}
					},
				});
			});
		}

		if (frm.doc.docstatus === 1) {
			frm.add_custom_button(__("Resend Now"), () => {
				frappe.confirm(__("Send this notification again right now?"), () => {
					frappe.call({
						method: "next_fcm.next_fcm.doctype.fcm_notification.fcm_notification.resend_notification",
						args: { notification_name: frm.doc.name },
						freeze: true,
						callback() {
							frappe.show_alert({
								message: __("Notification queued for resending."),
								indicator: "green",
							});
							frm.reload_doc();
						},
					});
				});
			});

			if (frm.doc.schedule_type === "Recurring") {
				const isPaused = frm.doc.status === "Paused";
				frm.add_custom_button(isPaused ? __("Resume Schedule") : __("Pause Schedule"), () => {
					frappe.call({
						method: "next_fcm.next_fcm.doctype.fcm_notification.fcm_notification.toggle_pause_recurring",
						args: { notification_name: frm.doc.name, pause: isPaused ? 0 : 1 },
						freeze: true,
						callback() {
							frm.reload_doc();
						},
					});
				});
			}
		}
	},
});
