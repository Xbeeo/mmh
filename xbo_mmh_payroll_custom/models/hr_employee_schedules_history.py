from odoo import fields, models


class HrEmployeeCalendarHistory(models.Model):
    _name = 'hr.employee.calendar.history'
    _description = 'Employee Working Schedule Change History'
    _order = 'id desc'

    employee_id = fields.Many2one(
        'hr.employee', string='Employee', required=True, ondelete='cascade', index=True,
    )
    month = fields.Selection(
        [
            ('1', 'January'), ('2', 'February'), ('3', 'March'), ('4', 'April'),
            ('5', 'May'), ('6', 'June'), ('7', 'July'), ('8', 'August'),
            ('9', 'September'), ('10', 'October'), ('11', 'November'), ('12', 'December'),
        ],
        string='Month', required=True,
    )
    year = fields.Integer(string='Year', required=True)
    previous_calendar_id = fields.Many2one('resource.calendar', string='Previous Working Schedule')
    new_calendar_id = fields.Many2one('resource.calendar', string='New Working Schedule')
    changed_by_id = fields.Many2one(
        'res.users', string='Changed By', required=True,
        default=lambda self: self.env.user,
    )