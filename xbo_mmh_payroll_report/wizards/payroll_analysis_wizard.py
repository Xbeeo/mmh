import io                      # To build the file in memory (no need to save it on disk)
import base64                  # Attachments store binary data base64-encoded
from datetime import date      # To build the first/last day of the selected year

import xlsxwriter              # Library that writes Excel files (ships with Odoo)

from odoo import api, fields, models
from odoo.exceptions import UserError

# Technical name of the employee code field on hr.employee
EMP_CODE_FIELD = 'employee_code'
# Payslip states used in the report (same as your PDF report: only Done payslips)
PAYSLIP_STATES = ('done',)
# External ids of the salary rule categories.
# Add 'om_hr_payroll.BASIC' to the allowance list if Basic Salary must also be part of "Allowance".
ALLOWANCE_CATEGORIES = ['om_hr_payroll.ALW']
DEDUCTION_CATEGORIES = ['om_hr_payroll.DED']


class PayrollAnalysisWizard(models.TransientModel):   # Transient = wizard, auto-deleted after a while
    _name = 'payroll.analysis.wizard'
    _description = 'Payroll Analysis Wizard'

    # The user can pick one or more months (up to 3 are fine, more also work)
    month_ids = fields.Many2many('fbr.tax.month', string='Months', required=True)
    # Year dropdown; the list comes from the method below
    year = fields.Selection(
        selection='_get_year_selection', string='Year', required=True,
        default=lambda self: str(fields.Date.today().year))   # Default is the current year
    # Employees are optional; if empty we take every employee that has a payslip in these months
    employee_ids = fields.Many2many('hr.employee', string='Employees')

    @api.model
    def _get_year_selection(self):
        current = fields.Date.today().year   # Current year
        # Last 5 years up to next year; each item is (value, label)
        return [(str(y), str(y)) for y in range(current - 5, current + 2)]

    def action_print(self):
        self.ensure_one()   # Make sure we are working on exactly one wizard record
        year = int(self.year)                              # Selection values are strings, convert to integer
        months = self.month_ids.sorted('number')           # Selected months in calendar order
        month_numbers = months.mapped('number')            # Plain list of month numbers, e.g. [9, 10]

        # Salary rule categories used for Allowance and Deduction
        allowance_cats = self.env['hr.salary.rule.category']
        for xml_id in ALLOWANCE_CATEGORIES:
            allowance_cats |= self.env.ref(xml_id)
        deduction_cats = self.env['hr.salary.rule.category']
        for xml_id in DEDUCTION_CATEGORIES:
            deduction_cats |= self.env.ref(xml_id)

        # Done payslips of the selected year (one query), then keep only the selected months
        domain = [
            ('state', 'in', PAYSLIP_STATES),
            ('date_from', '>=', date(year, 1, 1)),
            ('date_from', '<=', date(year, 12, 31)),
        ]
        if self.employee_ids:
            domain.append(('employee_id', 'in', self.employee_ids.ids))   # Only the selected employees
        payslips = self.env['hr.payslip'].search(domain)
        payslips = payslips.filtered(lambda p: p.date_from.month in month_numbers)
        if not payslips:
            raise UserError("No payslips found for the selected criteria.")

        # data[employee_id][month_number] = [allowance, deduction]  (summed if there are several payslips)
        data = {}
        for slip in payslips:
            lines = slip.line_ids
            allowance = sum(l.total for l in lines if l.salary_rule_id.category_id in allowance_cats)
            # Deduction rules give negative totals, abs() shows them as positive amounts
            deduction = abs(sum(l.total for l in lines if l.salary_rule_id.category_id in deduction_cats))
            values = data.setdefault(slip.employee_id.id, {}).setdefault(slip.date_from.month, [0.0, 0.0])
            values[0] += allowance
            values[1] += deduction

        # Build one row per employee: net of every month, total and difference
        rows = []
        for emp in payslips.mapped('employee_id'):
            month_data = data.get(emp.id, {})
            nets = []
            for number in month_numbers:
                if number in month_data:
                    nets.append(month_data[number][0] - month_data[number][1])   # Allowance - Deduction
                else:
                    nets.append(0.0)                                               # No payslip in this month
            total = sum(nets)
            # Difference = last month minus the month before it (0 if only one month is selected)
            difference = nets[-1] - nets[-2] if len(nets) > 1 else 0.0
            rows.append((difference, emp, month_data, nets, total))
        # Same order as the original sheet: smallest difference first, then by name
        rows.sort(key=lambda r: (r[0], r[1].name or ''))

        # Create the Excel workbook in memory
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('Payroll Analysis')

        # Header format: blue background, white bold text (same style as the other reports)
        header_fmt = workbook.add_format({
            'bold': True, 'font_color': 'white', 'bg_color': '#4A7EBB',
            'border': 1, 'align': 'center', 'valign': 'vcenter', 'text_wrap': True})
        title_fmt = workbook.add_format({'bold': True, 'align': 'center', 'font_size': 14})
        sub_fmt = workbook.add_format({'bold': True, 'align': 'center', 'font_size': 12})
        text_fmt = workbook.add_format({'border': 1})
        money_fmt = workbook.add_format({'border': 1, 'num_format': '#,##0.00'})                  # 80,000.00
        net_fmt = workbook.add_format({'border': 1, 'num_format': '#,##0;(#,##0);"-"'})           # 79,775 / (9,750) / -
        dash_fmt = workbook.add_format({'border': 1, 'align': 'right'})                           # "-" for a missing month
        total_text_fmt = workbook.add_format({'border': 1, 'bold': True})
        total_money_fmt = workbook.add_format({'border': 1, 'bold': True, 'num_format': '#,##0.00'})
        total_net_fmt = workbook.add_format({'border': 1, 'bold': True, 'num_format': '#,##0;(#,##0);"-"'})

        # Fixed columns, then 3 columns for every selected month, then Total and difference
        headers = ['S#', 'Code', 'Name', 'Status', 'Station', 'Department', 'Designation']
        for month in months:
            headers.append('Allowance (%s|%s)' % (month.name, year))
            headers.append('Deduction (%s|%s)' % (month.name, year))
            headers.append('%s-%s' % (str(year)[2:], month.name[:3]))    # e.g. 26-Sep (net of the month)
        headers += ['Total', 'difference']
        last_col = len(headers) - 1

        # Rows 0-2: company name, month range, print date (merged across all columns)
        today = fields.Date.context_today(self)
        sheet.merge_range(0, 0, 0, last_col, self.env.company.name, title_fmt)
        sheet.merge_range(1, 0, 1, last_col, 'From %s %s To %s %s' % (
            months[0].name, year, months[-1].name, year), sub_fmt)
        sheet.merge_range(2, 0, 2, last_col, 'Date: %s-%s-%s' % (today.day, today.month, today.year), sub_fmt)

        # For auto column width: remember the longest value of every column
        widths = [len(h) for h in headers]
        for col, h in enumerate(headers):
            sheet.write(3, col, h, header_fmt)   # Header goes on row 3

        # Column sums for the Total row at the bottom
        sums = [0.0] * len(headers)
        row = 4          # Data starts from row 4
        for serial, (difference, emp, month_data, nets, total) in enumerate(rows, start=1):
            code = emp[EMP_CODE_FIELD] if EMP_CODE_FIELD in emp._fields else ''
            values = [
                serial,
                code or '',
                emp.name or '',
                'Active' if emp.active else 'Inactive',
                emp.work_location_id.name or '',       # Station
                emp.department_id.name or '',
                emp.job_id.name or '',                 # Designation
            ]
            for col, val in enumerate(values):
                sheet.write(row, col, val, text_fmt)
                widths[col] = max(widths[col], len(str(val)))

            col = len(values)
            for index, number in enumerate(month_numbers):
                if number in month_data:
                    allowance, deduction = month_data[number]
                    sheet.write(row, col, allowance, money_fmt)
                    sheet.write(row, col + 1, deduction, money_fmt)
                    sheet.write(row, col + 2, nets[index], net_fmt)
                    sums[col] += allowance
                    sums[col + 1] += deduction
                    sums[col + 2] += nets[index]
                else:
                    # No payslip of this employee in this month
                    for extra in range(3):
                        sheet.write(row, col + extra, '-', dash_fmt)
                col += 3
            sheet.write(row, col, total, net_fmt)
            sheet.write(row, col + 1, difference, net_fmt)
            sums[col] += total
            sums[col + 1] += difference
            row += 1

        # Total row: sums of every money column
        sheet.write(row, 0, 'Total', total_text_fmt)
        for col in range(1, len(headers)):
            if col < 7:
                sheet.write(row, col, '', total_text_fmt)
            elif (col - 7) < 3 * len(months) and (col - 7) % 3 != 2:
                sheet.write(row, col, sums[col], total_money_fmt)   # Allowance and Deduction columns
            else:
                sheet.write(row, col, sums[col], total_net_fmt)     # Net, Total and difference columns

        for col, w in enumerate(widths):
            sheet.set_column(col, col, min(w + 3, 40))   # Auto width, but never wider than 40 characters

        workbook.close()   # Finish the file; bytes are now ready in `output`

        # Store the file as an attachment so it can be downloaded
        attachment = self.env['ir.attachment'].create({
            'name': 'Payroll Analysis.xlsx',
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