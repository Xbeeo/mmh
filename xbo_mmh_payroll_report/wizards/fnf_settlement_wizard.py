
# -*- coding: utf-8 -*-

from odoo import models, fields
from odoo.exceptions import ValidationError


class FnFSettlementWizard(models.TransientModel):
    _name = 'fnf.settlement.wizard'
    _description = 'FnF Settlement Report Wizard'

    employee_id = fields.Many2one(
        'hr.employee',
        string='Employee',
        required=True,
    )

    def action_print_report(self):
        self.ensure_one()

        payslip = self.env['hr.payslip'].search([
            ('employee_id', '=', self.employee_id.id),
            ('state', '=', 'done'),
        ], order='date_to desc, date_from desc, id desc', limit=1)

        if not payslip:
            raise ValidationError(
                'No completed payslip found for this employee!'
            )

        return self.env.ref(
            'xbo_mmh_payroll_report.action_fnf_settlement_report'
        ).report_action(payslip)
