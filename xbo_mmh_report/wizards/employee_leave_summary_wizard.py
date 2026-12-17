import io                      # To build the file in memory (no need to save it on disk)
import base64                  # Attachments store binary data base64-encoded
from datetime import date      # To build the first/last day of the selected year

import xlsxwriter              # Library that writes Excel files (ships with Odoo)

from odoo import api, fields, models
from odoo.exceptions import UserError

# Technical name of the employee code field on hr.employee
EMP_CODE_FIELD = 'employee_code'
# Leave states listed in the "Leave Taken" table (cancelled and draft leaves are left out)
LEAVE_LIST_STATES = ('confirm', 'validate1', 'validate', 'refuse')


class EmployeeLeaveSummaryWizard(models.TransientModel):   # Transient = wizard, auto-deleted after a while
    _name = 'employee.leave.summary.wizard'
    _description = 'Employee Leave Summary Wizard'

    # Year dropdown; the list comes from the method below
    year = fields.Selection(
        selection='_get_year_selection', string='Year', required=True,
        default=lambda self: str(fields.Date.today().year))   # Default is the current year
    # Employees are optional; if empty we take all active employees
    employee_ids = fields.Many2many('hr.employee', string='Employees')

    @api.model
    def _get_year_selection(self):
        current = fields.Date.today().year   # Current year
        # Last 5 years up to next year; each item is (value, label)
        return [(str(y), str(y)) for y in range(current - 5, current + 2)]

    def _get_duration_label(self, leave):
        # Full Day / Half Day / Hours, worked out from the number of days of the leave
        if leave.number_of_days >= 1:
            return 'Full Day'
        if leave.number_of_days == 0.5:
            return 'Half Day'
        return 'Hours'

    def action_print(self):
        self.ensure_one()   # Make sure we are working on exactly one wizard record
        year = int(self.year)                                  # Selection values are strings, convert to integer
        year_start, year_end = date(year, 1, 1), date(year, 12, 31)

        # If no employee is selected, take all active employees; otherwise the selected ones
        employees = self.employee_ids or self.env['hr.employee'].search([('active', '=', True)])
        employees = employees.sorted('name')

        # Approved allocations that are valid (even partly) in the selected year
        allocations = self.env['hr.leave.allocation'].search([
            ('employee_id', 'in', employees.ids),
            ('state', '=', 'validate'),
            ('date_from', '<=', year_end),
            '|', ('date_to', '=', False), ('date_to', '>=', year_start),   # No end date means no expiry
        ])
        # Leaves that start in the selected year
        leaves = self.env['hr.leave'].search([
            ('employee_id', 'in', employees.ids),
            ('state', 'in', LEAVE_LIST_STATES),
            ('request_date_from', '>=', year_start),
            ('request_date_from', '<=', year_end),
        ], order='request_date_from, id')

        # Only employees that have an allocation or a leave in this year get a block in the report
        ids_with_data = set(allocations.mapped('employee_id').ids) | set(leaves.mapped('employee_id').ids)
        employees = employees.filtered(lambda e: e.id in ids_with_data)
        if not employees:
            raise UserError("No leave data found for the selected criteria.")

        # Readable status labels (To Approve, Approved, ...) taken from the selection field itself
        state_labels = dict(self.env['hr.leave']._fields['state'].selection)

        # Create the Excel workbook in memory
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('Employee Leave Summary')

        # Header format: blue background, white bold text (same style as the other reports)
        header_fmt = workbook.add_format({
            'bold': True, 'font_color': 'white', 'bg_color': '#4A7EBB',
            'border': 1, 'align': 'center', 'valign': 'vcenter'})
        title_fmt = workbook.add_format({'bold': True, 'align': 'center', 'font_size': 14})
        sub_fmt = workbook.add_format({'bold': True, 'align': 'center', 'font_size': 12})
        section_fmt = workbook.add_format({'bold': True, 'align': 'center', 'font_size': 12})
        # Normal cell: border, text wraps so long reasons stay readable, aligned to the top
        text_fmt = workbook.add_format({'border': 1, 'text_wrap': True, 'valign': 'top'})
        emp_fmt = workbook.add_format({'bold': True, 'align': 'left', 'font_size': 12})
        num_fmt = workbook.add_format({'border': 1, 'valign': 'top', 'num_format': '0.00'})   # 12.00
        total_text_fmt = workbook.add_format({'border': 1, 'bold': True})
        total_num_fmt = workbook.add_format({'border': 1, 'bold': True, 'num_format': '0.00'})

        alloc_headers = ['RowNumber', 'LeaveType', 'LeaveQuota', 'Quota Start Date', 'Quota End Date',
                        'LeaveTaken', 'RemainingLeaves']
        taken_headers = ['RowNumber', 'LeaveType', 'Month', 'Year', 'Reason', 'LeaveDuration',
                         'ApplicationDate', 'FromDate', 'ToDate', 'NoOfDays','Approval By', 'Requested By', 'StatusName']
        total_cols = max(len(alloc_headers), len(taken_headers))   # Titles are merged across this many columns
        widths = [0] * total_cols                                  # For auto column width

        def put(r, c, val, fmt):
            # Write a cell and remember the longest line of the column (wrapped text spans several lines)
            sheet.write(r, c, val, fmt)
            longest = max((len(line) for line in str(val).split('\n')), default=0)
            widths[c] = max(widths[c], longest)

            # Title and year: written only once, at the very top of the sheet (merged across all columns)
        sheet.merge_range(0, 0, 0, total_cols - 1, 'Employee Leave Summary Report', title_fmt)
        sheet.merge_range(1, 0, 1, total_cols - 1, 'Year : %s' % year, sub_fmt)
        row = 3  # Row 2 stays blank; employee blocks start from row 3
        for emp in employees:
            emp_allocs = allocations.filtered(lambda a: a.employee_id == emp)
            emp_leaves = leaves.filtered(lambda l: l.employee_id == emp)

            # Employee line like: Javeria Abid IT (EC-92,PC-5)
            code = emp[EMP_CODE_FIELD] if EMP_CODE_FIELD in emp._fields else ''
            emp_title = '%s (EC-%s,PC-%s)' % (emp.name, code or '', emp.pin or '')

            # Employee name on the left side, above its own Leave Allocation and Leave Taken tables
            sheet.write(row, 0, emp_title, emp_fmt)
            row += 2  # One blank row after the employee name

            # ---------- Table 1: Leave Allocation ----------
            sheet.merge_range(row, 0, row, total_cols - 1, 'Leave Allocation', section_fmt)
            row += 1
            for col, h in enumerate(alloc_headers):
                put(row, col, h, header_fmt)
            row += 1

            sum_quota = sum_taken = sum_remaining = 0.0
            leave_types = emp_allocs.mapped('holiday_status_id').sorted(lambda t: (t.sequence, t.id))
            for index, leave_type in enumerate(leave_types, start=1):
                type_allocs = emp_allocs.filtered(lambda a: a.holiday_status_id == leave_type)
                quota = sum(type_allocs.mapped('number_of_days'))           # Total allocated days of this type
                starts = [a.date_from for a in type_allocs if a.date_from]
                ends = [a.date_to for a in type_allocs]
                start = min(starts) if starts else False                    # Earliest start of the allocations
                end = max(ends) if ends and all(ends) else False            # Latest end (empty if no expiry)

                # Approved leave days of this type in the selected year
                taken = sum(emp_leaves.filtered(
                    lambda l: l.holiday_status_id == leave_type and l.state == 'validate'
                ).mapped('number_of_days'))
                remaining = quota - taken

                values = [index, leave_type.name, quota,
                          start.strftime('%d-%B-%Y') if start else '',      # e.g. 01-January-2026
                          end.strftime('%d-%B-%Y') if end else '',          # e.g. 31-December-2026
                          taken, remaining]
                for col, val in enumerate(values):
                    put(row, col, val, num_fmt if col in (0, 2, 5, 6) else text_fmt)
                row += 1
                sum_quota += quota
                sum_taken += taken
                sum_remaining += remaining

            # Total row of the allocation table
            totals = ['Total', '', sum_quota, '', '', sum_taken, sum_remaining]
            for col, val in enumerate(totals):
                put(row, col, val, total_num_fmt if col in (2, 5, 6, 7) else total_text_fmt)
            row += 2   # One blank row after the table

            # ---------- Table 2: Leave Taken ----------
            sheet.merge_range(row, 0, row, total_cols - 1, 'Leave Taken', section_fmt)
            row += 1
            for col, h in enumerate(taken_headers):
                put(row, col, h, header_fmt)
            row += 1

            for index, leave in enumerate(emp_leaves, start=1):
                applied = fields.Datetime.context_timestamp(self, leave.create_date)   # In the user's timezone
                approver = leave.second_approver_id or leave.first_approver_id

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
                values = [
                    index,
                    leave.holiday_status_id.name or '',
                    leave.request_date_from.strftime('%B'),                 # Month name, e.g. January
                    leave.request_date_from.year,
                    leave.name or '',                                       # Reason (leave description)
                    self._get_duration_label(leave),                        # Full Day / Half Day / Hours
                    applied.strftime('%d-%B-%Y (%A)'),                      # e.g. 06-January-2026 (Tuesday)
                    leave.request_date_from.strftime('%d-%B-%Y (%A)'),
                    leave.request_date_to.strftime('%d-%B-%Y (%A)'),
                    leave.number_of_days,
                    approver.name or '',
                    leave.create_uid.name or '',
                    state_labels.get(leave.state, leave.state),             # e.g. Approved
                ]
                for col, val in enumerate(values):
                    put(row, col, val, text_fmt)
                row += 1

            row += 2   # Two blank rows before the next employee

        for col, w in enumerate(widths):
            sheet.set_column(col, col, min(w + 3, 50))   # Auto width, but never wider than 50 characters

        workbook.close()   # Finish the file; bytes are now ready in `output`

        # Store the file as an attachment so it can be downloaded
        attachment = self.env['ir.attachment'].create({
            'name': 'Employee Leave Summary Report.xlsx',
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