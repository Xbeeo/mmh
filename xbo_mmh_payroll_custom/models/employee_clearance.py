
from odoo import api, fields, models


DEPARTMENT_SELECTION = [
    ('administration', 'Administration'),
    ('accounts', 'Accounts'),
    ('it_records', 'IT / Records (if applicable)'),
    ('department_supervisor', 'Department Supervisor'),
    ('store_equipment', 'Store / Equipment'),
]


class EmployeeClearanceForm(models.Model):
    _name = 'employee.clearance.form'
    _description = 'Employee Exit & Clearance Form'

    # Employee Details
    employee_id = fields.Many2one(
        'hr.employee',
        string='Employee Name'
    )

    designation = fields.Char(
        string='Designation',
        related='employee_id.job_id.name',
        readonly=True
    )

    department = fields.Char(
        string='Department',
        related='employee_id.department_id.name',
        readonly=True
    )

    last_working_day = fields.Date(string='Last Working Day')
    date_of_resignation = fields.Date(string='Date of Resignation')
    reason_for_leaving = fields.Char(string='Reason for Leaving')

    contact_number = fields.Char(
        string='Contact Number',
        related='employee_id.mobile_phone',
        readonly=True
    )

    # Departmental Clearance
    clearance_line_ids = fields.One2many(
        'employee.clearance.line',
        'clearance_id',
        string='Departmental Clearance'
    )

    # Final Settlement & Approval
    outstanding_dues = fields.Float(
        string='Outstanding Dues',
        compute='_compute_outstanding_dues'
    )
    final_settlement_amount = fields.Float(string='Final Settlement Amount')

    employee_signature = fields.Char(string='Employee Signature')
    hr_verification = fields.Char(string='HR Verification')
    hr_verification_date = fields.Date(string='HR Verification Date')
    management_approval = fields.Char(string='Management Approval')
    management_approval_date = fields.Date(string='Management Approval Date')

    @api.depends('employee_id')
    def _compute_outstanding_dues(self):
        for rec in self:
            # Start every record from zero so the field is always set
            rec.outstanding_dues = 0.0

            if rec.employee_id:
                # 1) Total pending balance of the approved loans
                loans = self.env['hr.loan'].search([
                    ('employee_id', '=', rec.employee_id.id),
                    ('state', '=', 'approve'),
                ])
                loan_total = sum(loans.mapped('balance_amount'))

                # 2) Find the latest payslip of this employee (draft is also allowed)
                last_payslip = self.env['hr.payslip'].search([
                    ('employee_id', '=', rec.employee_id.id),
                    ('state', '=', 'draft'),
                ], order='date_to desc, id desc', limit=1)

                # 3) Sum of the Deduction list amounts of that payslip
                deduction_total = sum(last_payslip.deduction_line_ids.mapped('amount'))

                # Final dues = loan balance + payslip deductions
                rec.outstanding_dues = loan_total + deduction_total

class EmployeeClearanceLine(models.Model):
    _name = 'employee.clearance.line'
    _description = 'Employee Clearance Departmental Line'

    clearance_id = fields.Many2one(
        'employee.clearance.form',
        string='Clearance Form',
        ondelete='cascade'
    )

    department = fields.Selection(
        DEPARTMENT_SELECTION,
        string='Department',
        required=True
    )

    cleared = fields.Selection(
        [
            ('yes', 'Yes'),
            ('no', 'No'),
        ],
        string='Cleared (Yes / No)'
    )

    remarks = fields.Char(string='Remarks')
    signature = fields.Char(string='Signature')
    date = fields.Date(string='Date')
