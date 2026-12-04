import base64
import io
from collections import defaultdict
from datetime import datetime, time, timedelta

import pytz
import xlsxwriter

from odoo import _, fields, models
from odoo.exceptions import UserError


class AttendanceWorkingHoursSummaryWizard(models.TransientModel):
    _name = 'attendance.working.hours.summary.wizard'
    _description = 'Attendance Working Hours Summary Wizard'

    date_from = fields.Date(string='Date From', required=True, default=fields.Date.today)
    date_to = fields.Date(string='Date To', required=True, default=fields.Date.today)
    employee_ids = fields.Many2many(
        'hr.employee',
        'attendance_hours_summary_wizard_employee_rel',
        'wizard_id',
        'employee_id',
        string='Employees',
    )

    @staticmethod
    def _format_hours(value):
        """Convert float hours to HH:MM text. Negative values keep the minus sign."""
        total_minutes = int(round(abs(value) * 60))
        hours, minutes = divmod(total_minutes, 60)
        sign = '-' if value < 0 and total_minutes else ''
        return '%s%02d:%02d' % (sign, hours, minutes)

    def _get_calendar_hours(self, calendar):
        """Return {weekday number: scheduled work hours} of a working schedule
        (0 = Monday ... 6 = Sunday). Lunch lines are not counted as work time."""
        hours = defaultdict(float)
        for line in calendar.attendance_ids:
            if line.day_period == 'lunch':
                continue
            hours[int(line.dayofweek)] += line.hour_to - line.hour_from
        return dict(hours)

    def _get_holiday_dates(self, public_leaves, calendar, company):
        """Return the set of local dates that are public holidays for this
        working schedule and company."""
        dates = set()
        for leave in public_leaves:
            # Skip holidays that belong to another schedule or another company
            if leave.calendar_id and leave.calendar_id != calendar:
                continue
            if leave.company_id and leave.company_id != company:
                continue
            leave_start = fields.Datetime.context_timestamp(self, leave.date_from).date()
            leave_end = fields.Datetime.context_timestamp(self, leave.date_to).date()
            for i in range((leave_end - leave_start).days + 1):
                dates.add(leave_start + timedelta(days=i))
        return dates

    def _get_report_data(self):
        """Build one summary row per employee for the selected date range."""
        self.ensure_one()
        if self.date_from > self.date_to:
            raise UserError(_("Date From cannot be later than Date To."))

        # Read the selected employees with active_test off, otherwise archived
        # (inactive) employees are hidden from the many2many
        selected_employees = self.with_context(active_test=False).employee_ids
        # If no employee is selected, use all employees (active and inactive)
        employees = selected_employees or self.env['hr.employee'].with_context(
            active_test=False
        ).search([])
        employees = employees.sorted('name')

        # Convert the start and end of the range from the user's timezone to UTC,
        # because Odoo stores datetimes in UTC
        tz = pytz.timezone(self.env.context.get('tz') or self.env.user.tz or 'UTC')
        start_utc = tz.localize(
            datetime.combine(self.date_from, time.min)
        ).astimezone(pytz.utc).replace(tzinfo=None)
        # End = midnight of the day after date_to, so date_to is fully included
        end_utc = tz.localize(
            datetime.combine(self.date_to + timedelta(days=1), time.min)
        ).astimezone(pytz.utc).replace(tzinfo=None)

        # One single search for all attendances of the range
        attendances = self.env['hr.attendance'].search([
            ('employee_id', 'in', employees.ids),
            ('check_in', '>=', start_utc),
            ('check_in', '<', end_utc),
        ])
        # Per employee: the set of dates with attendance, and the worked hours of each date
        present_days = defaultdict(set)
        worked_by_day = defaultdict(float)
        for att in attendances:
            local_in = fields.Datetime.context_timestamp(self, att.check_in)
            att_day = local_in.date()
            present_days[att.employee_id.id].add(att_day)
            worked_by_day[(att.employee_id.id, att_day)] += att.worked_hours

        # One single search for the public holidays (leaves without a resource)
        public_leaves = self.env['resource.calendar.leaves'].search([
            ('resource_id', '=', False),
            ('date_from', '<', end_utc),
            ('date_to', '>=', start_utc),
        ])

        # List of all dates from date_from to date_to (both included)
        days = [
            self.date_from + timedelta(days=i)
            for i in range((self.date_to - self.date_from).days + 1)
        ]
        total_days = len(days)

        # Caches, so the same schedule / holiday set is not recomputed per employee
        calendar_hours_cache = {}
        holiday_cache = {}

        result = []
        for index, employee in enumerate(employees, start=1):
            calendar = employee.resource_calendar_id
            if calendar.id not in calendar_hours_cache:
                calendar_hours_cache[calendar.id] = self._get_calendar_hours(calendar)
            hours_by_weekday = calendar_hours_cache[calendar.id]

            holiday_key = (calendar.id, employee.company_id.id)
            if holiday_key not in holiday_cache:
                holiday_cache[holiday_key] = self._get_holiday_dates(
                    public_leaves, calendar, employee.company_id,
                )
            holiday_dates = holiday_cache[holiday_key]

            employee_present_days = present_days.get(employee.id, set())
            schedule_days = scheduled_present = present_on_holiday = 0
            scheduled_hours = 0.0
            employee_worked = 0.0
            holiday_worked_time = 0.0
            for day in days:
                weekday = day.weekday()
                if weekday in hours_by_weekday and day not in holiday_dates:
                    # A scheduled working day
                    schedule_days += 1
                    scheduled_hours += hours_by_weekday[weekday]
                    if day in employee_present_days:
                        scheduled_present += 1
                    # Hours worked on scheduled working days
                    employee_worked += worked_by_day.get((employee.id, day), 0.0)
                elif day in employee_present_days:
                    # Weekend or public holiday, but the employee was present
                    present_on_holiday += 1
                    # Hours worked on that holiday
                    holiday_worked_time += worked_by_day.get((employee.id, day), 0.0)

            # Absent = scheduled days on which the employee did not come
            total_absent = schedule_days - scheduled_present
            # Short/Excess of the scheduled days only
            sch_short_excess = scheduled_hours - employee_worked
            # Total Short/Excess = scheduled hours - (scheduled-day work + holiday work)
            short_excess = scheduled_hours - (employee_worked + holiday_worked_time)

            total_work_time = employee_worked + holiday_worked_time

            result.append([
                index,
                employee.employee_code or '',
                employee.pin or '',
                employee.name,
                'Active' if employee.active else 'Inactive',
                employee.work_location_id.name or '',
                employee.department_id.name or '',
                employee.job_id.name or '',
                total_days,
                schedule_days,
                scheduled_present,
                present_on_holiday,
                total_absent,
                self._format_hours(scheduled_hours),
                self._format_hours(employee_worked),
                self._format_hours(sch_short_excess),
                self._format_hours(holiday_worked_time),
                self._format_hours(total_work_time),
                self._format_hours(short_excess),
            ])
        return result

    def action_print_excel(self):
        self.ensure_one()
        data = self._get_report_data()

        # Create the workbook in memory (nothing is written to disk)
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('Working Hours Summary')
        sheet.hide_gridlines(2)

        def make_format(**props):
            # Common font and vertical alignment for every format
            return workbook.add_format({'font_name': 'Calibri', 'valign': 'vcenter', **props})

        # Formats: blue header, plain cells, red for short time, green for excess
        title_fmt = make_format(bold=True, font_size=18, font_color='#1F4E78', align='center')
        info_fmt = make_format(bold=True, font_size=11)
        info_right_fmt = make_format(bold=True, font_size=11, align='right')
        header_fmt = make_format(
            bold=True, font_color='#FFFFFF', bg_color='#1F4E78', border=1, align='center',
        )
        cell_fmt = make_format(border=1, align='center')
        short_fmt = make_format(
            border=1, align='center', font_color='#9C0006', bg_color='#FFC7CE',
        )
        excess_fmt = make_format(
            border=1, align='center', font_color='#006100', bg_color='#C6EFCE',
        )

        headers = [
            'S#', 'Code', 'Punch Code', 'Employee Name', 'Status', 'Station',
            'Department', 'Designation', 'Total Days', 'Schedule Days', 'Schedule Present',
            'Present On Holiday', 'Schedule Absent', 'Total Scheduled Time',
            'Schedule Worked Time', 'Schedule Short/Excess', 'Holiday Work Time', 'Total Worked Time',
            'Total Short/Excess',
        ]
        last_col = len(headers) - 1
        # Columns that get the red (short) / green (excess) colour:
        # Schedule Short/Excess and Total Short/Excess
        short_excess_cols = (last_col - 2, last_col)
        # Start every column width from the header length; it grows with the data
        col_widths = [len(header) for header in headers]

        # Title row and the Date From / Date To row
        sheet.set_row(0, 32)
        sheet.merge_range(
            0, 0, 0, last_col, 'Attendance Working Hours Summary Report', title_fmt,
        )
        sheet.merge_range(
            1, 0, 1, 2, 'Date From: %s' % self.date_from.strftime('%d/%m/%Y'), info_fmt,
        )
        sheet.merge_range(
            1, last_col - 2, 1, last_col,
            'Date To: %s' % self.date_to.strftime('%d/%m/%Y'), info_right_fmt,
        )

        # Column header row
        header_row = 3
        sheet.set_row(header_row, 24)
        for col, header in enumerate(headers):
            sheet.write(header_row, col, header, header_fmt)

        # Data rows: one row per employee
        row = header_row + 1
        for line in data:
            for col, value in enumerate(line):
                fmt = cell_fmt
                if col in short_excess_cols:
                    # Positive = short (red), negative = excess (green)
                    if value.startswith('-'):
                        fmt = excess_fmt
                    elif value != '00:00':
                        fmt = short_fmt
                sheet.write(row, col, value, fmt)
                # Remember the longest text of each column for auto width
                col_widths[col] = max(col_widths[col], len(str(value)))
            row += 1

        # Auto-fit: set each column width to its longest text (plus some padding)
        for col, width in enumerate(col_widths):
            sheet.set_column(col, col, width + 3)
        # Keep the header row and the first 4 columns visible while scrolling
        sheet.freeze_panes(header_row + 1, 4)
        # Print settings: landscape, fit all columns on one page width
        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
        workbook.close()

        # Save the file as an attachment and return a download link
        file_name = 'Attendance_Working_Hours_Summary_%s_to_%s.xlsx' % (
            self.date_from.strftime('%d-%m-%Y'), self.date_to.strftime('%d-%m-%Y'),
        )
        attachment = self.env['ir.attachment'].create({
            'name': file_name,
            'type': 'binary',
            'datas': base64.b64encode(output.getvalue()),
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'self',
        }