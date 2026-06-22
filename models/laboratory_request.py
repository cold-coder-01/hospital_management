from odoo import api, fields, models
from odoo.exceptions import UserError


class HospitalLaboratoryTest(models.Model):
    _name = "hospital.laboratory.test"
    _description = "Laboratory Test"
    _order = "name"

    name = fields.Char(required=True, tracking=True)
    code = fields.Char(tracking=True)
    category = fields.Selection(
        [
            ("hematology", "Hematology"),
            ("chemistry", "Chemistry"),
            ("microbiology", "Microbiology"),
            ("serology", "Serology"),
            ("urinalysis", "Urinalysis"),
            ("stool", "Stool"),
            ("pathology", "Pathology"),
            ("other", "Other"),
        ],
        tracking=True,
    )
    sample_type = fields.Selection(
        [
            ("blood", "Blood"),
            ("urine", "Urine"),
            ("stool", "Stool"),
            ("swab", "Swab"),
            ("sputum", "Sputum"),
            ("tissue", "Tissue"),
            ("other", "Other"),
        ],
        tracking=True,
    )
    description = fields.Text()
    active = fields.Boolean(default=True)
    result_count = fields.Integer(
        compute="_compute_result_count",
        string="Results",
    )

    @api.depends("name", "code")
    def _compute_display_name(self):
        for test in self:
            if test.code:
                test.display_name = f"{test.code} - {test.name}"
            else:
                test.display_name = test.name or "New Test"

    def _compute_result_count(self):
        ResultLine = self.env["hospital.laboratory.result.line"]
        for test in self:
            if not test.id:
                test.result_count = 0
                continue
            test.result_count = len(
                ResultLine.search([("test_id", "=", test.id)]).mapped("result_id")
            )

    def action_view_results(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Laboratory Results",
            "res_model": "hospital.laboratory.result",
            "view_mode": "list,form",
            "target": "current",
            "domain": [("line_ids.test_id", "=", self.id)],
            "context": {},
        }


class HospitalLaboratoryRequest(models.Model):
    _name = "hospital.laboratory.request"
    _description = "Laboratory Request"
    _order = "request_date desc, id desc"

    name = fields.Char(readonly=True, copy=False, default="New")
    patient_id = fields.Many2one(
        "hospital.patient",
        required=True,
        ondelete="restrict",
        tracking=True,
    )
    physician_id = fields.Many2one(
        "hospital.doctor",
        string="Physician",
        required=True,
        tracking=True,
    )
    appointment_id = fields.Many2one(
        "hospital.appointment",
        tracking=True,
    )
    evaluation_id = fields.Many2one(
        "hospital.patient.evaluation",
        tracking=True,
    )
    diagnosis_id = fields.Many2one(
        "hospital.patient.diagnosis",
        tracking=True,
    )
    treatment_plan_id = fields.Many2one(
        "hospital.treatment.plan",
        tracking=True,
    )
    request_date = fields.Date(
        default=fields.Date.context_today,
        required=True,
        tracking=True,
    )
    priority = fields.Selection(
        [
            ("routine", "Routine"),
            ("urgent", "Urgent"),
            ("stat", "STAT"),
        ],
        default="routine",
        required=True,
        tracking=True,
    )
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("requested", "Requested"),
            ("sample_collected", "Sample Collected"),
            ("in_progress", "In Progress"),
            ("cancelled", "Cancelled"),
        ],
        default="draft",
        required=True,
        tracking=True,
    )
    line_ids = fields.One2many(
        "hospital.laboratory.request.line",
        "request_id",
        string="Requested Tests",
    )
    result_ids = fields.One2many(
        "hospital.laboratory.result",
        "request_id",
        string="Laboratory Results",
    )
    result_count = fields.Integer(
        compute="_compute_result_count",
        string="Results",
    )
    clinical_notes = fields.Text()
    instructions = fields.Text()
    active = fields.Boolean(default=True)

    @api.depends("name", "patient_id")
    def _compute_display_name(self):
        for request in self:
            if request.name and request.name != "New":
                request.display_name = request.name
            elif request.patient_id:
                request.display_name = f"Lab Request - {request.patient_id.display_name}"
            else:
                request.display_name = "New Lab Request"

    def _compute_result_count(self):
        for request in self:
            if not request.id:
                request.result_count = 0
                continue
            request.result_count = self.env["hospital.laboratory.result"].search_count(
                [("request_id", "=", request.id)]
            )

    def action_view_results(self):
        self.ensure_one()
        LabResult = self.env["hospital.laboratory.result"]
        latest_result = LabResult.search(
            [("request_id", "=", self.id)],
            order="result_date desc, id desc",
            limit=1,
        )
        action = {
            "type": "ir.actions.act_window",
            "name": "Laboratory Result",
            "res_model": "hospital.laboratory.result",
            "view_mode": "form",
            "target": "current",
            "domain": [("request_id", "=", self.id)],
            "context": {
                "default_request_id": self.id,
                "default_patient_id": self.patient_id.id,
                "default_physician_id": self.physician_id.id,
            },
        }
        if latest_result:
            action["res_id"] = latest_result.id
        return action

    @api.model_create_multi
    def create(self, vals_list):
        sequence = self.env["ir.sequence"]
        for vals in vals_list:
            if not vals.get("name") or vals.get("name") == "New":
                vals["name"] = sequence.next_by_code(
                    "hospital.laboratory.request.sequence"
                ) or "New"
        requests = super().create(vals_list)
        for request in requests:
            request._create_audit_log(
                action_type="create",
                description="Laboratory request created.",
                new_value=request._audit_summary(
                    ["name", "patient_id", "physician_id", "request_date", "priority", "state"]
                ),
            )
        return requests

    def write(self, vals):
        tracked_vals = {
            key: value
            for key, value in vals.items()
            if key not in ("write_date", "write_uid", "display_name")
        }
        old_values = {
            request.id: request._audit_summary(tracked_vals.keys())
            for request in self
        }
        result = super().write(vals)
        if tracked_vals and not self.env.context.get("skip_laboratory_request_write_audit"):
            action_type = "archive" if vals.get("active") is False else "update"
            description = (
                "Laboratory request archived."
                if action_type == "archive"
                else "Laboratory request updated."
            )
            for request in self:
                request._create_audit_log(
                    action_type=action_type,
                    description=description,
                    old_value=old_values.get(request.id),
                    new_value=request._audit_summary(tracked_vals.keys()),
                )
        return result

    def unlink(self):
        if not self.env.user.has_group(
            "hospital_management.group_hospital_system_administrator"
        ):
            for request in self:
                request._create_audit_log(
                    action_type="delete_attempt",
                    description="Laboratory request deletion blocked.",
                    old_value=request._audit_summary(
                        ["name", "patient_id", "physician_id", "priority", "state"]
                    ),
                )
            raise UserError(
                "Laboratory requests are sensitive health records. Cancel or archive them instead of deleting."
            )
        return super().unlink()

    def action_confirm_request(self):
        """Confirm the lab request and move to requested state."""
        for request in self:
            if request.state != "draft":
                raise UserError("Only draft requests can be confirmed.")
            old_state = request.state
            request.with_context(skip_laboratory_request_write_audit=True).write(
                {"state": "requested"}
            )
            request._log_state_change(old_state)

    def action_mark_sample_collected(self):
        """Mark sample as collected."""
        for request in self:
            if request.state != "requested":
                raise UserError("Only requested lab requests can be marked as sample collected.")
            old_state = request.state
            request.with_context(skip_laboratory_request_write_audit=True).write(
                {"state": "sample_collected"}
            )
            request._log_state_change(old_state)

    def action_mark_in_progress(self):
        """Mark request as in progress."""
        for request in self:
            if request.state != "sample_collected":
                raise UserError(
                    "Only lab requests with samples collected can be marked as in progress."
                )
            old_state = request.state
            request.with_context(skip_laboratory_request_write_audit=True).write(
                {"state": "in_progress"}
            )
            request._log_state_change(old_state)

    def action_cancel(self):
        """Cancel the lab request."""
        for request in self:
            if request.state not in ["draft", "requested"]:
                raise UserError("Only draft or requested lab requests can be cancelled.")
            old_state = request.state
            request.with_context(skip_laboratory_request_write_audit=True).write(
                {"state": "cancelled"}
            )
            request._log_state_change(old_state)

    def action_reset_to_draft(self):
        """Reset cancelled request back to draft."""
        for request in self:
            if request.state != "cancelled":
                raise UserError("Only cancelled requests can be reset to draft.")
            old_state = request.state
            request.with_context(skip_laboratory_request_write_audit=True).write(
                {"state": "draft"}
            )
            request._log_state_change(old_state)

    def _log_state_change(self, old_state):
        self._create_audit_log(
            action_type="state_change",
            description="Laboratory request state changed.",
            old_value=f"State: {old_state}",
            new_value=f"State: {self.state}",
        )

    def _audit_summary(self, field_names):
        values = []
        for field_name in field_names:
            if field_name in self._fields:
                value = self[field_name]
                if hasattr(value, "mapped"):
                    value = ", ".join(value.mapped("display_name"))
                values.append(f"{field_name}: {value}")
        return "; ".join(values)

    def _create_audit_log(self, action_type, description, old_value=False, new_value=False):
        try:
            audit_log = self.env["hospital.audit.log"]
        except KeyError:
            return
        for request in self:
            audit_log.with_context(audit_user_id=self.env.user.id).sudo().create_log(
                patient_id=request.patient_id.id,
                model_name=request._name,
                record_id=request.id,
                action_type=action_type,
                description=description,
                old_value=old_value,
                new_value=new_value,
            )


class HospitalLaboratoryRequestLine(models.Model):
    _name = "hospital.laboratory.request.line"
    _description = "Laboratory Request Line"
    _order = "sequence, id"

    request_id = fields.Many2one(
        "hospital.laboratory.request",
        required=True,
        ondelete="cascade",
    )
    test_id = fields.Many2one(
        "hospital.laboratory.test",
        required=True,
        tracking=True,
    )
    sample_type = fields.Selection(
        [
            ("blood", "Blood"),
            ("urine", "Urine"),
            ("stool", "Stool"),
            ("swab", "Swab"),
            ("sputum", "Sputum"),
            ("tissue", "Tissue"),
            ("other", "Other"),
        ],
        tracking=True,
    )
    special_instruction = fields.Char()
    sequence = fields.Integer(default=10)

    @api.onchange("test_id")
    def _onchange_test_id(self):
        """Set sample_type from test when test is selected."""
        if self.test_id and self.test_id.sample_type:
            self.sample_type = self.test_id.sample_type

    def unlink(self):
        if not self.env.user.has_group(
            "hospital_management.group_hospital_system_administrator"
        ):
            for line in self:
                if line.request_id:
                    line.request_id._create_audit_log(
                        action_type="delete_attempt",
                        description="Laboratory request line deletion blocked.",
                        old_value=f"Test: {line.test_id.display_name}",
                    )
            raise UserError(
                "Laboratory request lines are sensitive health records. Archive or cancel the request instead of deleting lines."
            )
        return super().unlink()
