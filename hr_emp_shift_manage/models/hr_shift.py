from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class HrShift(models.Model):
    _name = 'hr.shift'
    _description = 'Employee Shift'
    _order = 'sequence, id'

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    buffer_minutes = fields.Integer(
        string='Buffer (Minutes)', default=60,
        help="Attendance recorded up to the specified number of minutes before the shift starts and after the shift ends will be counted as part of that shift.")
    company_id = fields.Many2one(
        'res.company', default=lambda self: self.env.company)
    line_ids = fields.One2many(
        'hr.shift.line', 'shift_id', string='Timings', copy=True)

    def action_recompute_attendance(self):
        attendances = self.env['hr.attendance'].sudo().search([])
        attendances.modified(['check_in'])
        self.env.flush_all()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Done'),
                'message': _('Attendance shifts recomputed.'),
                'type': 'success',
            },
        }


class HrShiftLine(models.Model):
    _name = 'hr.shift.line'
    _description = 'Employee Shift Timing'
    _order = 'dayofweek, hour_from'

    shift_id = fields.Many2one(
        'hr.shift', required=True, ondelete='cascade')
    dayofweek = fields.Selection([
        ('0', 'Monday'), ('1', 'Tuesday'), ('2', 'Wednesday'),
        ('3', 'Thursday'), ('4', 'Friday'), ('5', 'Saturday'),
        ('6', 'Sunday')], string='Day of Week', required=True, default='0')
    hour_from = fields.Float(string='From', required=True)
    hour_to = fields.Float(string='To', required=True)
    duration = fields.Float(compute='_compute_duration')

    @api.depends('hour_from', 'hour_to')
    def _compute_duration(self):
        for line in self:
            if line.hour_to > line.hour_from:
                line.duration = line.hour_to - line.hour_from
            else:
                line.duration = 24.0 - line.hour_from + line.hour_to

    @api.constrains('hour_from', 'hour_to')
    def _check_hours(self):
        for line in self:
            if not (0.0 <= line.hour_from < 24.0 and 0.0 <= line.hour_to <= 24.0):
                raise ValidationError(_("Time must be between 00:00 and 24:00."))
            if line.hour_from == line.hour_to:
                raise ValidationError(_("'From' and 'To' cannot be the same."))
