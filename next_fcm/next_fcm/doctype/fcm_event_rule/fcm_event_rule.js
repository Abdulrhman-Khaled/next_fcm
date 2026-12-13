frappe.ui.form.on("FCM Event Rule", {
	refresh(frm) {
		frm.trigger("populate_doctype_fields");
	},

	document_type(frm) {
		frm.trigger("populate_doctype_fields");
	},

	populate_doctype_fields(frm) {
		const dt = frm.doc.document_type;
		if (!dt) return;

		frappe.model.with_doctype(dt, () => {
			const meta = frappe.get_meta(dt);
			if (!meta || !meta.fields) return;

			const allFields = [];
			const recipientCandidates = ["owner", "modified_by"];
			const tableFields = [];
			const imageFields = [];

			meta.fields.forEach((df) => {
				if (!df.fieldname) return;
				if (!["Section Break", "Column Break", "Tab Break", "HTML", "Button"].includes(df.fieldtype)) {
					allFields.push(df.fieldname);
				}
				if (["Link", "Dynamic Link"].includes(df.fieldtype)) {
					recipientCandidates.push(df.fieldname);
				}
				if (df.fieldtype === "Table") {
					tableFields.push(df.fieldname);
				}
				if (["Attach Image", "Attach"].includes(df.fieldtype)) {
					imageFields.push(df.fieldname);
				}
			});

			frm.set_df_property("watch_field", "options", allFields);
			frm.set_df_property("recipient_field", "options", [...new Set(recipientCandidates)]);
			frm.set_df_property("child_table_field", "options", tableFields);
			frm.set_df_property("image_field", "options", imageFields);
		});
	},
});
