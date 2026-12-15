from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models


class HrAttendance(models.Model):
    _inherit = 'hr.attendance'

    shift_id = fields.Many2one(
        'hr.shift', string='Worked Shift',
        compute='_compute_shift_id',
        store=True,
        readonly=True, index=True)

    current_shift_id = fields.Many2one(
        'hr.shift',related='employee_id.shift_id',
    )

    requester_id = fields.Many2one(
        'hr.employee', string='Requester',
        compute='_compute_roaster_data',
        store=True, readonly=True)

    requester_shift_id = fields.Many2one(
        'hr.shift', string='Requester Shift',
        compute='_compute_roaster_data',
        store=True, readonly=True)

    @api.depends('check_in', 'employee_id', 'employee_id.tz')
    def _compute_roaster_data(self):
        Roaster = self.env['hr.roaster'].sudo()
        for att in self:
            roaster = Roaster
            if att.check_in and att.employee_id:
                tz = pytz.timezone(att.employee_id.tz or self.env.user.tz or 'UTC')
                local_date = pytz.utc.localize(att.check_in).astimezone(tz).date()
                roaster = Roaster.search([
                    ('state', '=', 'confirm'),
                    ('substitute_id', '=', att.employee_id.id),
                    ('date', '=', local_date),
                ], limit=1)
            att.requester_id = roaster.requester_id
            att.requester_shift_id = roaster.shift_id


    @api.depends('check_in', 'employee_id.tz', 'employee_id.shift_ids')
    def _compute_shift_id(self):

        all_shifts = self.env['hr.shift'].sudo().search([])
        for att in self:
            att.shift_id = att._get_matching_shift(all_shifts)

    def _get_matching_shift(self, all_shifts):
        self.ensure_one()
        if not self.check_in:
            return False

        tz = pytz.timezone(self.employee_id.tz or self.env.user.tz or 'UTC')

        check_in = pytz.utc.localize(self.check_in).astimezone(tz).replace(tzinfo=None)
        employee_shifts = self.employee_id.sudo().shift_ids
        shift = self._match_shift(check_in, employee_shifts)
        if shift:
            return shift.id
        shift = self._match_shift(check_in, all_shifts)
        return shift.id if shift else False

    def _match_shift(self, check_in, shifts):
        best_shift, best_gap = self.env['hr.shift'], None
        for shift in shifts:
            if shift.company_id and shift.company_id != self.employee_id.company_id:
                continue
            buffer = timedelta(minutes=shift.buffer_minutes)
            for line in shift.line_ids:
                for offset in (-1, 0, 1):
                    day = check_in.date() + timedelta(days=offset)
                    if int(line.dayofweek) != day.weekday():
                        continue
                    start = datetime.combine(day, time.min) + timedelta(hours=line.hour_from)
                    end = start + timedelta(hours=line.duration)
                    if start - buffer <= check_in <= end + buffer:
                        gap = abs(check_in - start)
                        if best_gap is None or gap < best_gap:
                            best_shift, best_gap = shift, gap
        return best_shift
