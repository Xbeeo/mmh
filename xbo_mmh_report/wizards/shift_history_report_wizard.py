import io                      # To build the file in memory (no need to save it on disk)
import base64                  # Attachments store binary data base64-encoded
from datetime import datetime, time, timedelta   # For the date range boundaries

import pytz                    # Timezone handling (user timezone -> UTC)
import xlsxwriter              # Library that writes Excel files (ships with Odoo)

from odoo import fields, models
from odoo.exceptions import UserError

# Technical names of employee fields; change them if your database uses different names.
# A field that does not exist simply gives an empty cell (no error).
EMP_CODE_FIELD = 'employee_code'
JOINING_FIELD = 'joining_date'
CONFIRMATION_FIELD = 'confirmation_date'
STATUS_FIELD = 'employee_status'


class ShiftHistoryReportWizard(models.TransientModel):   # Transient = wizard, auto-deleted after a while
    _name = 'shift.history.report.wizard'
    _description = 'Shift History Report Wizard'

    date_from = fields.Date(string='Date From', required=True, default=fields.Date.today)
    date_to = fields.Date(string='Date To', required=True, default=fields.Date.today)
    # Employees are optional; if empty we take all employees
    employee_ids = fields.Many2many('hr.employee', string='Employees')

    def _get_field_text(self, record, field_name):
        """Return any field of a record as readable text; empty text if the field is missing or empty."""
        if field_name not in record._fields:
            return ''                                   # Field does not exist in this database
        field = record._fields[field_name]
        value = record[field_name]
        if not value:
            return ''
        if field.type == 'selection':
            # Show the label (e.g. Permanent) instead of the technical value
            return dict(field._description_selection(self.env)).get(value, value)
        if field.type == 'many2one':
            return value.display_name
        if field.type == 'date':
            return value.strftime('%d-%B-%Y')           # e.g. 15-August-2015
        if field.type == 'datetime':
            return fields.Datetime.context_timestamp(self, value).strftime('%d-%B-%Y')
        return str(value)

    def action_print(self):
        self.ensure_one()   # Make sure we are working on exactly one wizard record
        if self.date_from > self.date_to:
            raise UserError("Date From cannot be after Date To.")

        # Local (user timezone) day boundaries converted to UTC, because create_date is stored in UTC
        tz = pytz.timezone(self.env.user.tz or 'UTC')
        dt_start = tz.localize(datetime.combine(self.date_from, time.min)).astimezone(pytz.UTC).replace(tzinfo=None)
        dt_end = tz.localize(
            datetime.combine(self.date_to + timedelta(days=1), time.min)).astimezone(pytz.UTC).replace(tzinfo=None)

        # History records created between Date From and Date To (end is exclusive)
        domain = [('create_date', '>=', dt_start), ('create_date', '<', dt_end)]
        if self.employee_ids:
            domain.append(('employee_id', 'in', self.employee_ids.ids))   # Only the selected employees
        history = self.env['hr.employee.calendar.history'].search(domain)

        if self.employee_ids:
            employees = self.employee_ids
        else:
            # All active employees, plus employees (even archived) that have a history record in this range
            employees = self.env['hr.employee'].search([('active', '=', True)]) | history.mapped('employee_id')
        employees = employees.sorted('id')
        if not employees:
            raise UserError("No employees found for the selected criteria.")

        # Create the Excel workbook in memory
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('Shift History Report')

        # Header format: blue background, white bold text (same style as the other reports)
        header_fmt = workbook.add_format({
            'bold': True, 'font_color': 'white', 'bg_color': '#4A7EBB',
            'border': 1, 'align': 'center', 'valign': 'vcenter'})
        title_fmt = workbook.add_format({'bold': True, 'align': 'center', 'font_size': 14})
        sub_fmt = workbook.add_format({'bold': True, 'align': 'center', 'font_size': 12})
        text_fmt = workbook.add_format({'border': 1})

        headers = ['S#', 'EmployeeName', 'CnicNo', 'Station', 'DepartmentName', 'EmployeeStatus',
                   'DesignationName', 'JoiningDate', 'ConfirmationDate', 'Email',
                   'Date', 'CreatedBy', 'PreviousShift', 'CurrentShift']

        # Row 0: title, row 1: date range (merged across all columns), row 2 is a blank gap
        sheet.merge_range(0, 0, 0, len(headers) - 1, 'Shift History Report', title_fmt)
        sheet.merge_range(1, 0, 1, len(headers) - 1, 'From %s To %s' % (
            self.date_from.strftime('%Y/%m/%d'), self.date_to.strftime('%Y/%m/%d')), sub_fmt)

        # For auto column width: remember the longest value of every column
        widths = [len(h) for h in headers]
        for col, h in enumerate(headers):
            sheet.write(3, col, h, header_fmt)   # Header goes on row 3

        row = 4          # Data starts from row 4
        serial = 1       # S# counter
        for emp in employees:
            # Employee columns are the same for every row of this employee
            code = emp[EMP_CODE_FIELD] if EMP_CODE_FIELD in emp._fields else ''
            emp_values = [
                '(%s) %s' % (code, emp.name) if code else emp.name,   # e.g. (P-02) Abida Mehnaz
                emp.identification_id or '',                          # CNIC
                emp.work_location_id.name or '',                      # Station
                emp.department_id.name or '',
                emp.contract_type_id.name or '',             # e.g. Permanent
                emp.job_id.name or '',                                # Designation
                emp.contract_date_start.strftime('%d-%B-%Y') if emp.contract_date_start else '',   # JoiningDate, e.g. 15-August-2015
                self._get_field_text(emp, CONFIRMATION_FIELD),
                emp.work_email or '',
            ]

            # This employee's history rows in time order
            emp_history = history.filtered(lambda h: h.employee_id == emp).sorted(lambda h: (h.create_date, h.id))
            if emp_history:
                shift_rows = []
                for h in emp_history:
                    changed_on = fields.Datetime.context_timestamp(self, h.create_date)   # In the user's timezone
                    shift_rows.append([
                        changed_on.strftime('%d-%B-%Y'),              # e.g. 01-November-2026
                        h.changed_by_id.name or '',
                        h.previous_calendar_id.name or 'OFF',         # No previous schedule means OFF
                        h.new_calendar_id.name or 'OFF',
                    ])
            else:
                # No history in this range: Previous is OFF, Current is the employee's working schedule now
                shift_rows = [['', '', 'OFF', emp.resource_calendar_id.name or 'OFF']]

            for shift_values in shift_rows:
                values = [serial] + emp_values + shift_values
                for col, val in enumerate(values):
                    sheet.write(row, col, val, text_fmt)
                    widths[col] = max(widths[col], len(str(val)))
                row += 1
                serial += 1

        for col, w in enumerate(widths):
            sheet.set_column(col, col, w + 3)   # Auto width, +3 for a little padding

        workbook.close()   # Finish the file; bytes are now ready in `output`

        # Store the file as an attachment so it can be downloaded
        attachment = self.env['ir.attachment'].create({
            'name': 'Shift History Report.xlsx',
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