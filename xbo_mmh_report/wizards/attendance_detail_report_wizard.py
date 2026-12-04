import base64
import io
from collections import defaultdict
from datetime import datetime, time, timedelta

import pytz
import xlsxwriter

from odoo import _, fields, models
from odoo.exceptions import UserError


class AttendanceDetailReportWizard(models.TransientModel):
    _name = 'attendance.detail.report.wizard'
    _description = 'Attendance Detail Report Wizard'

    date_from = fields.Date(string='Date From', required=True, default=fields.Date.today)
    date_to = fields.Date(string='Date To', required=True, default=fields.Date.today)
    employee_ids = fields.Many2many(
        'hr.employee',
        'attendance_detail_wizard_employee_rel',
        'wizard_id',
        'employee_id',
        string='Employees',
    )

    def _get_working_days(self, employee):
        """Return the set of working weekdays of the employee's schedule
        (0 = Monday ... 6 = Sunday). Any other weekday is treated as a weekend."""
        calendar = employee.resource_calendar_id
        if not calendar:
            # No schedule set: treat every day as a working day (no Holiday)
            return set(range(7))
        return {int(day) for day in calendar.attendance_ids.mapped('dayofweek')}

    def _get_report_data(self):
        """Build the report rows for every selected employee and every date
        between date_from and date_to."""
        self.ensure_one()
        if self.date_from > self.date_to:
            raise UserError(_("Date From cannot be later than Date To."))

        # Read the selected employees with active_test off, otherwise archived
        # (inactive) employees are hidden from the many2many and treated as "none selected"
        selected_employees = self.with_context(active_test=False).employee_ids
        # If no employee is selected, use all employees (active and inactive)
        employees = selected_employees or self.env['hr.employee'].with_context(
                active_test=False
            ).search([])
        employees = employees.sorted('name')

        # Convert the start and end of the range from the user's timezone to UTC,
        # because Odoo stores check_in / check_out in UTC
        tz = pytz.timezone(self.env.context.get('tz') or self.env.user.tz or 'UTC')
        start_utc = tz.localize(
            datetime.combine(self.date_from, time.min)
        ).astimezone(pytz.utc).replace(tzinfo=None)
        # End = midnight of the day after date_to, so date_to is fully included
        end_utc = tz.localize(
            datetime.combine(self.date_to + timedelta(days=1), time.min)
        ).astimezone(pytz.utc).replace(tzinfo=None)

        # One single search for the whole date range and all employees
        attendances = self.env['hr.attendance'].search([
            ('employee_id', 'in', employees.ids),
            ('check_in', '>=', start_utc),
            ('check_in', '<', end_utc),
        ], order='check_in asc')

        # Group attendances by (employee id, local date of check-in)
        day_map = defaultdict(list)
        for att in attendances:
            local_in = fields.Datetime.context_timestamp(self, att.check_in)
            day_map[(att.employee_id.id, local_in.date())].append(att)

        # NEW: approved (validated) time off records that overlap the date range
        leaves = self.env['hr.leave'].with_context(active_test=False).search([
            ('employee_id', 'in', employees.ids),
            ('state', '=', 'validate'),
            ('date_from', '<', end_utc),
            ('date_to', '>=', start_utc),
        ])
        # NEW: for every employee, the set of local dates covered by approved leaves
        leave_days = defaultdict(set)
        for leave in leaves:
            leave_start = fields.Datetime.context_timestamp(self, leave.date_from).date()
            leave_end = fields.Datetime.context_timestamp(self, leave.date_to).date()
            for i in range((leave_end - leave_start).days + 1):
                leave_days[leave.employee_id.id].add(leave_start + timedelta(days=i))

        # List of all dates from date_from to date_to (both included)
        days = [
            self.date_from + timedelta(days=i)
            for i in range((self.date_to - self.date_from).days + 1)
        ]

        result = []
        for employee in employees:
            working_days = self._get_working_days(employee)
            status = 'Active' if employee.active else 'Inactive'
            # Columns that stay the same for every date of this employee
            common = [
                employee.employee_code or '',
                employee.pin or '',
                status,
                employee.parent_id.name or '',
                employee.work_location_id.name or '',
                employee.department_id.name or '',
                employee.job_id.name or '',
                employee.shift_id.display_name or '',
            ]
            lines = []
            for index, day in enumerate(days, start=1):
                records = day_map.get((employee.id, day), [])
                time_in = time_out = ''
                if records:
                    # Time In = first check-in of the day
                    first_in = fields.Datetime.context_timestamp(self, records[0].check_in)
                    time_in = first_in.strftime('%I:%M %p')
                    # Time Out = check-out of the last attendance of the day
                    last = records[-1]
                    if last.check_out:
                        last_out = fields.Datetime.context_timestamp(self, last.check_out)
                        time_out = last_out.strftime('%I:%M %p')
                        remarks = 'Present'
                    else:
                        remarks = 'Present, Time out is missing'
                elif day.weekday() not in working_days:
                    # No attendance and the day is a weekend in the working schedule
                    remarks = 'Holiday'
                else:
                    # No attendance on a working day
                    remarks = 'Absent'
                # NEW: Time Off column, "Approved" if a validated leave covers this day
                time_off = 'Approved' if day in leave_days.get(employee.id, set()) else ''
                # Row order: S#, Date, E.Code ... Shift, Time In, Time Out, Remarks, Time Off
                lines.append([
                    index, day.strftime('%d/%m/%Y'), *common,
                    time_in, time_out, remarks, time_off,
                ])
            result.append({'employee': employee.name, 'lines': lines})
        return result

    def action_print_excel(self):
        self.ensure_one()
        data = self._get_report_data()

        # Create the workbook in memory (nothing is written to disk)
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('Attendance Detail')
        sheet.hide_gridlines(2)

        def make_format(**props):
            # Common font and vertical alignment for every format
            return workbook.add_format({'font_name': 'Calibri', 'valign': 'vcenter', **props})

        # Formats: blue header, light blue employee row, coloured remarks
        title_fmt = make_format(bold=True, font_size=18, font_color='#1F4E78', align='center')
        info_fmt = make_format(bold=True, font_size=11)
        info_right_fmt = make_format(bold=True, font_size=11, align='right')
        header_fmt = make_format(
            bold=True, font_color='#FFFFFF', bg_color='#1F4E78', border=1, align='center',
        )
        employee_fmt = make_format(
            bold=True, font_color='#1F4E78', bg_color='#DDEBF7', border=1,
        )
        cell_fmt = make_format(border=1, align='center')
        remark_fmts = {
            'Present': make_format(
                border=1, align='center', font_color='#006100', bg_color='#C6EFCE',
            ),
            'Absent': make_format(
                border=1, align='center', font_color='#9C0006', bg_color='#FFC7CE',
            ),
            'Holiday': make_format(
                border=1, align='center', font_color='#7F6000', bg_color='#FFEB9C',
            ),
            'Present, Time out is missing': make_format(
                border=1, align='center', font_color='#9C5700', bg_color='#F8CBAD',
            ),
            # NEW: colour for the Time Off column
            'Approved': make_format(
                border=1, align='center', font_color='#1F4E78', bg_color='#BDD7EE',
            ),
        }

        # NEW: 'Time Off' added as the last column
        headers = [
            'S#', 'Date', 'E.Code', 'P.Code', 'Status', 'Manager Name', 'Station',
            'Department', 'Designation', 'Shift', 'Time In', 'Time Out', 'Remarks',
            'Time Off',
        ]
        last_col = len(headers) - 1
        # Start every column width from the header length; it grows with the data
        col_widths = [len(header) for header in headers]

        # Title row and the Date From / Date To row
        sheet.set_row(0, 32)
        sheet.merge_range(0, 0, 0, last_col, 'Attendance Detail Report', title_fmt)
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

        # Data rows: employee name row first, then one row per date
        row = header_row + 1
        for block in data:
            sheet.merge_range(
                row, 0, row, last_col, 'Employee: %s' % block['employee'], employee_fmt,
            )
            row += 1
            for line in block['lines']:
                for col, value in enumerate(line):
                    # NEW: the last two columns (Remarks and Time Off) get a colour
                    # based on their value
                    if col >= last_col - 1:
                        fmt = remark_fmts.get(value, cell_fmt)
                    else:
                        fmt = cell_fmt
                    sheet.write(row, col, value, fmt)
                    # Remember the longest text of each column for auto width
                    col_widths[col] = max(col_widths[col], len(str(value)))
                row += 1

        # Auto-fit: set each column width to its longest text (plus some padding)
        for col, width in enumerate(col_widths):
            sheet.set_column(col, col, width + 3)
        # Keep the header visible while scrolling
        sheet.freeze_panes(header_row + 1, 0)
        # Print settings: landscape, fit all columns on one page width
        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
        workbook.close()

        # Save the file as an attachment and return a download link
        file_name = 'Attendance_Detail_Report_%s_to_%s.xlsx' % (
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