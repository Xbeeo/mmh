from odoo import fields, models


class HrEmployee(models.Model):
    """Extends the 'hr.employee' model to include loan_count."""
    _inherit = "hr.employee"

    loan_count = fields.Integer(
        string="Loan Count",
        help="Number of loans associated with the employee",
        compute='_compute_loan_count')

    def _compute_loan_count(self):
        """Compute the number of loans associated with the employee."""
        for rec in self:
            rec.loan_count = rec.env['hr.loan'].search_count(
                [('employee_id', '=', rec.id)])

    def write(self, vals):
        if 'resource_calendar_id' not in vals:
            return super().write(vals)

        old_calendars = {employee.id: employee.resource_calendar_id for employee in self}


        res = super().write(vals)
        if 'manual_attendance' in vals:
            self._sync_kiosk_group()
        today = fields.Date.context_today(self)
        history_vals = []
        for employee in self:
            old_calendar = old_calendars[employee.id]
            new_calendar = employee.resource_calendar_id
            # Log only if the schedule really changed
            if old_calendar != new_calendar:
                history_vals.append({
                    'employee_id': employee.id,
                    'month': str(today.month),
                    'year': today.year,
                    'previous_calendar_id': old_calendar.id,
                    'new_calendar_id': new_calendar.id,
                    'changed_by_id': self.env.user.id,
                })
        if history_vals:
            self.env['hr.employee.calendar.history'].sudo().create(history_vals)

        return res

    def _get_calendar_at(self, target_date):
        self.ensure_one()

        target_date = target_date if not isinstance(target_date, str) else fields.Date.from_string(target_date)

        histories = self.env['hr.employee.calendar.history'].search(
            [('employee_id', '=', self.id)],
            order='create_date asc, id asc'
        )

        # History na ho to employee ka current schedule
        if not histories:
            return self.resource_calendar_id or self.company_id.resource_calendar_id

        # Pehli change se pehle wala schedule
        calendar = histories[0].previous_calendar_id

        for history in histories:
            change_date = fields.Datetime.to_datetime(history.create_date).date()

            if change_date <= target_date:
                calendar = history.new_calendar_id
            else:
                break

        return calendar or self.resource_calendar_id or self.company_id.resource_calendar_id


