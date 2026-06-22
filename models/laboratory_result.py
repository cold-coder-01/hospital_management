from odoo import api, fields, models
from odoo.exceptions import UserError


class HospitalLaboratoryResult(models.Model):
    _name = "hospital.laboratory.result"
    _description = "Laboratory Result"
    _order = "result_date desc, id desc"

    name = fields.Char(readonly=True, copy=False, default="New")
    request_id = fields.Many2one(
        "hospital.laboratory.request",
        required=True,
        ondelete="restrict",
    )
    patient_id = fields.Many2one(
        "hospital.patient",
        required=True,
        ondelete="restrict",
    )
    physician_id = fields.Many2one(
        "hospital.doctor",
        string="Physician",
    )
    lab_technician_id = fields.Many2one(
        "res.users",
        default=lambda self: self.env.user,
    )
    result_date = fields.Date(
        default=fields.Date.context_today,
        required=True,
    )
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("entered", "Entered"),
            ("validated", "Validated"),
            ("released", "Released"),
            ("cancelled", "Cancelled"),
        ],
        default="draft",
        required=True,
    )
    line_ids = fields.One2many(
        "hospital.laboratory.result.line",
        "result_id",
        string="Result Lines",
    )
    interpretation = fields.Text()
    remarks = fields.Text()
    active = fields.Boolean(default=True)

    @api.depends("name", "patient_id")
    def _compute_display_name(self):
        for result in self:
            if result.name and result.name != "New":
                result.display_name = result.name
            elif result.patient_id:
                result.display_name = f"New Lab Result - {result.patient_id.display_name}"
            else:
                result.display_name = "New Lab Result"

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        request_id = values.get("request_id") or self.env.context.get("default_request_id")
        if request_id:
            request = self.env["hospital.laboratory.request"].browse(request_id)
            if request.exists():
                values.setdefault("patient_id", request.patient_id.id)
                values.setdefault("physician_id", request.physician_id.id)
                if "line_ids" in fields_list and not values.get("line_ids"):
                    values["line_ids"] = self._prepare_result_lines_from_request(request)
        return values

    @api.onchange("request_id")
    def _onchange_request_id(self):
        if not self.request_id:
            return
        self.patient_id = self.request_id.patient_id
        self.physician_id = self.request_id.physician_id
        if not self.line_ids:
            self.line_ids = self._prepare_result_lines_from_request(self.request_id)

    @api.model
    def _prepare_result_lines_from_request(self, request):
        return [
            (
                0,
                0,
                {
                    "test_id": line.test_id.id,
                    "sample_type": line.sample_type,
                    "sequence": line.sequence,
                },
            )
            for line in request.line_ids
        ]

    @api.model_create_multi
    def create(self, vals_list):
        sequence = self.env["ir.sequence"]
        for vals in vals_list:
            if not vals.get("name") or vals.get("name") == "New":
                vals["name"] = sequence.next_by_code(
                    "hospital.laboratory.result.sequence"
                ) or "New"
            if vals.get("request_id") and not vals.get("patient_id"):
                request = self.env["hospital.laboratory.request"].browse(vals["request_id"])
                vals["patient_id"] = request.patient_id.id
                vals.setdefault("physician_id", request.physician_id.id)
            if vals.get("request_id") and not vals.get("line_ids"):
                request = self.env["hospital.laboratory.request"].browse(vals["request_id"])
                vals["line_ids"] = self._prepare_result_lines_from_request(request)
        results = super().create(vals_list)
        for result in results:
            result._create_audit_log(
                action_type="create",
                description="Laboratory result created.",
                new_value=result._audit_summary(
                    ["name", "request_id", "patient_id", "physician_id", "result_date", "state"]
                ),
            )
        return results

    def write(self, vals):
        tracked_vals = {
            key: value
            for key, value in vals.items()
            if key not in ("write_date", "write_uid", "display_name")
        }
        old_values = {
            result.id: result._audit_summary(tracked_vals.keys())
            for result in self
        }
        result = super().write(vals)
        if tracked_vals and not self.env.context.get("skip_laboratory_result_write_audit"):
            action_type = "archive" if vals.get("active") is False else "update"
            description = (
                "Laboratory result archived."
                if action_type == "archive"
                else "Laboratory result updated."
            )
            for lab_result in self:
                lab_result._create_audit_log(
                    action_type=action_type,
                    description=description,
                    old_value=old_values.get(lab_result.id),
                    new_value=lab_result._audit_summary(tracked_vals.keys()),
                )
        return result

    def unlink(self):
        if not self.env.user.has_group(
            "hospital_management.group_hospital_system_administrator"
        ):
            for result in self:
                result._create_audit_log(
                    action_type="delete_attempt",
                    description="Laboratory result deletion blocked.",
                    old_value=result._audit_summary(
                        ["name", "request_id", "patient_id", "physician_id", "state"]
                    ),
                )
            raise UserError(
                "Laboratory results are sensitive health records. Cancel or archive them instead of deleting."
            )
        return super().unlink()

    def action_mark_entered(self):
        for result in self:
            if result.state != "draft":
                raise UserError("Only draft laboratory results can be marked as entered.")
            old_state = result.state
            result.with_context(skip_laboratory_result_write_audit=True).write(
                {"state": "entered"}
            )
            result._log_state_change(old_state)

    def action_validate(self):
        for result in self:
            if result.state != "entered":
                raise UserError("Only entered laboratory results can be validated.")
            old_state = result.state
            result.with_context(skip_laboratory_result_write_audit=True).write(
                {"state": "validated"}
            )
            result._log_state_change(old_state)

    def action_release(self):
        for result in self:
            if result.state != "validated":
                raise UserError("Only validated laboratory results can be released.")
            old_state = result.state
            result.with_context(skip_laboratory_result_write_audit=True).write(
                {"state": "released"}
            )
            result._log_state_change(old_state)

    def action_cancel(self):
        for result in self:
            if result.state not in ("draft", "entered"):
                raise UserError("Only draft or entered laboratory results can be cancelled.")
            old_state = result.state
            result.with_context(skip_laboratory_result_write_audit=True).write(
                {"state": "cancelled"}
            )
            result._log_state_change(old_state)

    def action_reset_to_draft(self):
        manager_or_admin = self.env.user.has_group(
            "hospital_management.group_hospital_manager"
        ) or self.env.user.has_group(
            "hospital_management.group_hospital_system_administrator"
        )
        for result in self:
            if result.state not in ("cancelled", "released"):
                raise UserError("Only cancelled or released laboratory results can reset to draft.")
            if result.state == "released" and not manager_or_admin:
                raise UserError(
                    "Only Hospital Managers or System Administrators can reset released laboratory results."
                )
            old_state = result.state
            result.with_context(skip_laboratory_result_write_audit=True).write(
                {"state": "draft"}
            )
            result._log_state_change(old_state)

    def _log_state_change(self, old_state):
        self._create_audit_log(
            action_type="state_change",
            description="Laboratory result state changed.",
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
        for result in self:
            audit_log.with_context(audit_user_id=self.env.user.id).sudo().create_log(
                patient_id=result.patient_id.id,
                model_name=result._name,
                record_id=result.id,
                action_type=action_type,
                description=description,
                old_value=old_value,
                new_value=new_value,
            )


class HospitalLaboratoryResultLine(models.Model):
    _name = "hospital.laboratory.result.line"
    _description = "Laboratory Result Line"
    _order = "sequence, id"

    result_id = fields.Many2one(
        "hospital.laboratory.result",
        required=True,
        ondelete="cascade",
    )
    test_id = fields.Many2one(
        "hospital.laboratory.test",
        required=True,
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
    )
    result_value = fields.Char()
    unit = fields.Char()
    reference_range = fields.Char()
    abnormal_flag = fields.Selection(
        [
            ("normal", "Normal"),
            ("low", "Low"),
            ("high", "High"),
            ("critical", "Critical"),
            ("abnormal", "Abnormal"),
        ],
        default="normal",
    )
    notes = fields.Text()
    sequence = fields.Integer(default=10)

    @api.onchange("test_id")
    def _onchange_test_id(self):
        if self.test_id and self.test_id.sample_type:
            self.sample_type = self.test_id.sample_type

    def unlink(self):
        if not self.env.user.has_group(
            "hospital_management.group_hospital_system_administrator"
        ):
            for line in self:
                if line.result_id:
                    line.result_id._create_audit_log(
                        action_type="delete_attempt",
                        description="Laboratory result line deletion blocked.",
                        old_value=f"Test: {line.test_id.display_name}",
                    )
            raise UserError(
                "Laboratory result lines are sensitive health records. Cancel or archive the result instead of deleting lines."
            )
        return super().unlink()
