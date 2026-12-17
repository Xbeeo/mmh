import io                      # To build the file in memory (no need to save it on disk)
import base64                  # Attachments store binary data base64-encoded
from datetime import datetime, timedelta   # For date arithmetic (day by day checks)

import xlsxwriter              # Library that writes Excel files (ships with Odoo)

from odoo import fields, models

# Technical name of the "Date of Joining" field on hr.employee.
# Change this if your database uses a different field name.
DOJ_FIELD = 'joining_date'


class LeaveRequestReportWizard(models.TransientModel):   # Transient = wizard, records are auto-deleted after a while
    _name = 'leave.request.report.wizard'
    _description = 'Leave Request Report Wizard'

    date_from = fields.Date(string='Date From', required=True, default=fields.Date.today)
    date_to = fields.Date(string='Date To', required=True, default=fields.Date.today)
    # Employees are optional; if empty we take leave requests of all employees
    employee_ids = fields.Many2many('hr.employee', string='Employees')

    def _get_calendar_info(self, calendar, win_start, win_end, cache):
        """Return (working weekdays, public holiday dates) of a working schedule, computed once per calendar."""
        if calendar.id in cache:
            return cache[calendar.id]   # Already computed, reuse it (faster)
        # Weekdays (0=Monday ... 6=Sunday) on which this schedule has working hours
        weekdays = {int(a.dayofweek) for a in calendar.attendance_ids if not a.display_type}
        holidays = set()
        # Public holidays = schedule leaves that are not tied to any employee (resource_id is empty)
        hol_records = self.env['resource.calendar.leaves'].search([
            ('resource_id', '=', False),
            ('calendar_id', 'in', [False, calendar.id]),
            ('date_from', '<=', datetime.combine(win_end, datetime.max.time())),
            ('date_to', '>=', datetime.combine(win_start, datetime.min.time())),
        ])
        for hol in hol_records:
            # Convert UTC datetimes to the user's timezone so the date is correct
            start = fields.Datetime.context_timestamp(self, hol.date_from).date()
            end = fields.Datetime.context_timestamp(self, hol.date_to).date()
            day = start
            while day <= end:                    # Add every date of the holiday range
                holidays.add(day)
                day += timedelta(days=1)
        cache[calendar.id] = (weekdays, holidays)
        return cache[calendar.id]

    def _get_club_sandwich_days(self, leave, win_start, win_end, cache):
        """Return (club_days, sandwich_days) for one leave request."""
        emp = leave.employee_id
        calendar = emp.resource_calendar_id or emp.company_id.resource_calendar_id
        if not calendar:
            return 0, 0   # No working schedule, nothing to calculate
        weekdays, holidays = self._get_calendar_info(calendar, win_start, win_end, cache)

        def is_off(day):
            # A day is off if it is not a working weekday or it is a public holiday
            return day.weekday() not in weekdays or day in holidays

        leave_start = leave.request_date_from
        leave_end = leave.request_date_to

        # Sandwich days: off days between the leave start and end date
        sandwich = 0
        day = leave_start
        while day <= leave_end:
            if is_off(day):
                sandwich += 1
            day += timedelta(days=1)

        # Club days: off days attached directly before the leave start and after the leave end
        club = 0
        day = leave_start - timedelta(days=1)
        steps = 0
        while is_off(day) and steps < 14:   # steps < 14 is a safety stop against endless loops
            club += 1
            steps += 1
            day -= timedelta(days=1)
        day = leave_end + timedelta(days=1)
        steps = 0
        while is_off(day) and steps < 14:
            club += 1
            steps += 1
            day += timedelta(days=1)
        return club, sandwich

    def action_print(self):
        self.ensure_one()   # Make sure we are working on exactly one wizard record

        # Leave requests that overlap the selected date range
        domain = [
            ('request_date_from', '<=', self.date_to),
            ('request_date_to', '>=', self.date_from),
        ]
        if self.employee_ids:
            domain.append(('employee_id', 'in', self.employee_ids.ids))   # Only selected employees
        leaves = self.env['hr.leave'].search(domain, order='request_date_from, id')

        # Date window used to load public holidays once (30 days extra on both sides for club days)
        if leaves:
            win_start = min(leaves.mapped('request_date_from')) - timedelta(days=30)
            win_end = max(leaves.mapped('request_date_to')) + timedelta(days=30)
        else:
            win_start, win_end = self.date_from, self.date_to
        calendar_cache = {}   # Holds working weekdays and holidays per schedule

        # Readable status labels (To Approve, Approved, ...) taken from the selection field itself
        state_labels = dict(self.env['hr.leave']._fields['state'].selection)

        # Create the Excel workbook in memory
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('Leave Request Report')

        # Header format: blue background, white bold text (same style as the other reports)
        header_fmt = workbook.add_format({
            'bold': True, 'font_color': 'white', 'bg_color': '#4A7EBB',
            'border': 1, 'align': 'center', 'valign': 'vcenter'})
        title_fmt = workbook.add_format({'bold': True, 'align': 'center', 'font_size': 14})
        subtitle_fmt = workbook.add_format({'bold': True, 'align': 'center', 'font_size': 12})
        # Normal cell: border, text wraps so long reasons stay readable, aligned to the top
        text_fmt = workbook.add_format({'border': 1, 'text_wrap': True, 'valign': 'top'})
        num_fmt = workbook.add_format({'border': 1, 'valign': 'top'})   # Number cell

        headers = [
            'Emp. Name', 'Station Name', 'Department Name', 'Designation', 'DOJ',
            'Created On', 'From Date', 'To Date', 'Leave Days', 'Club Days', 'Sandwich Days',
            'Leave Type', 'Status', 'Approval By', 'Requested By', 'Approval/ Rejection Date',
            'Days taken in approval/ rejection', 'Reason',
        ]
        number_cols = (8, 9, 10, 16)   # Leave Days, Club Days, Sandwich Days, Days taken

        # Row 0: main title, row 1: selected date range (both merged across all columns)
        sheet.merge_range(0, 0, 0, len(headers) - 1, 'Leave Request Report', title_fmt)
        subtitle = 'From %s To %s' % (self.date_from.strftime('%d-%b-%Y'), self.date_to.strftime('%d-%b-%Y'))
        sheet.merge_range(1, 0, 1, len(headers) - 1, subtitle, subtitle_fmt)

        # For auto column width: remember the longest value of every column
        widths = [len(h) for h in headers]
        for col, h in enumerate(headers):
            sheet.write(3, col, h, header_fmt)   # Header goes on row 3 (row 2 is a blank gap)

        row = 4   # Data starts from row 4
        for leave in leaves:
            emp = leave.employee_id

            # Created On in the user's timezone, e.g. 20-Nov-2026 03:57 PM
            created = fields.Datetime.context_timestamp(self, leave.create_date)

            # Approver: second approver if there was a second approval, otherwise the first approver
            approver = leave.second_approver_id or leave.first_approver_id

            # If approval fields are empty, get approver from chatter tracking
            if not approver:
                for message in leave.message_ids.sorted(
                        key=lambda m: m.date or fields.Datetime.now(),
                        reverse=True
                ):
                    state_tracking = message.tracking_value_ids.filtered(
                        lambda t: t.field_id.name == 'state'
                    )

                    if state_tracking and message.author_id:
                        approver = message.author_id
                        break

            # Approval/Rejection date: last update of the request, only when it is approved or refused
            decided = None
            if leave.state in ('validate', 'refuse'):
                decided = fields.Datetime.context_timestamp(self, leave.write_date)

            # Days between request creation and approval/rejection
            days_taken = (decided.date() - created.date()).days if decided else ''

            # Date of joining; safe if the field does not exist in this database
            doj = emp[DOJ_FIELD] if DOJ_FIELD in emp._fields else False

            # Club days and sandwich days of this leave
            club_days, sandwich_days = self._get_club_sandwich_days(leave, win_start, win_end, calendar_cache)

            values = [
                emp.name or '',
                emp.work_location_id.name or '',                       # Station Name
                emp.department_id.name or '',
                emp.job_id.name or '',                                 # Designation
                doj.strftime('%d-%b-%y') if doj else '',               # e.g. 28-Mar-22
                created.strftime('%d-%b-%Y %I:%M %p'),                 # e.g. 20-Nov-2026 03:57 PM
                leave.request_date_from.strftime('%d-%B-%Y (%A)'),     # e.g. 21-November-2026 (Saturday)
                leave.request_date_to.strftime('%d-%B-%Y (%A)'),
                leave.number_of_days,
                club_days,
                sandwich_days,
                leave.holiday_status_id.name or '',                    # Leave Type
                state_labels.get(leave.state, leave.state),            # Status label
                approver.name or '',
                leave.create_uid.name or '',                           # Requested By
                decided.strftime('%d-%b-%y') if decided else '',       # e.g. 20-Nov-26
                days_taken,
                leave.name or '',                                      # Reason (leave description)
            ]
            for col, val in enumerate(values):
                sheet.write(row, col, val, num_fmt if col in number_cols else text_fmt)
                # Width tracking: use the longest line, because wrapped text spans several lines
                longest = max((len(line) for line in str(val).split('\n')), default=0)
                widths[col] = max(widths[col], longest)
            row += 1

        for col, w in enumerate(widths):
            sheet.set_column(col, col, min(w + 3, 50))   # Auto width, but never wider than 50 characters

        workbook.close()   # Finish the file; bytes are now ready in `output`

        # Store the file as an attachment so it can be downloaded
        attachment = self.env['ir.attachment'].create({
            'name': 'Leave Request Report.xlsx',
            'type': 'binary',
            'datas': base64.b64encode(output.getvalue()),
            'res_model': self._name,
            'res_id': self.id,
        })
        return {
            'type': 'ir.actions.act_url',   # Tells the browser to open a URL
            'url': '/web/content/%s?download=true' % attachment.id,   # Starts the file download
            'target': 'self',
        }