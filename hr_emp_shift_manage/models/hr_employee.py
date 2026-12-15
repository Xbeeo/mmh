from odoo import fields, models


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    shift_ids = fields.Many2many(
        'hr.shift',
        'hr_employee_hr_shift_rel',
        'employee_id', 'shift_id',
        string='Allowed Shifts')

    shift_id = fields.Many2one(comodel_name='hr.shift',string='Current Shift')
