import io                      # To build the file in memory (no need to save it on disk)
import base64                  # Attachments store binary data base64-encoded
from datetime import date      # To build the first/last date of the selected year

import xlsxwriter              # Library that writes Excel files (ships with Odoo)

from odoo import api, fields, models


class FbrTaxReportWizard(models.TransientModel):   # Transient = wizard, records are auto-deleted after a while
    _name = 'fbr.tax.report.wizard'
    _description = 'FBR Tax Report Wizard'

    # Many2many so the user can pick more than one month
    month_ids = fields.Many2many(
        'fbr.tax.month',
        string='Months',
        required=True,
    )
    # Year dropdown; the list comes from the method below
    year = fields.Selection(
        selection='_get_year_selection',
        string='Year',
        required=True,
        default=lambda self: str(fields.Date.today().year),   # Default is the current year
    )
    # Employees are optional; if empty we use all active employees
    employee_ids = fields.Many2many('hr.employee', string='Employees')

    @api.model
    def _get_year_selection(self):
        current = fields.Date.today().year   # Current year
        # Last 5 years up to next year; each item is (value, label)
        return [(str(y), str(y)) for y in range(current - 5, current + 2)]

    def action_print(self):
        self.ensure_one()                    # Make sure we are working on exactly one wizard record
        year = int(self.year)                # Selection values are strings, convert to integer
        months = self.month_ids.sorted('number')       # Selected months in calendar order
        month_numbers = months.mapped('number')        # Plain list of month numbers, e.g. [10, 11]

        # If no employee is selected, take all active employees; otherwise the selected ones
        employees = self.employee_ids or self.env['hr.employee'].search([('active', '=', True)])

        # Fetch the whole year's payslips in one query (faster), skipping cancelled ones
        payslips = self.env['hr.payslip'].search([
            ('employee_id', 'in', employees.ids),
            ('state', '=', 'done'),
            ('date_from', '>=', date(year, 1, 1)),
            ('date_from', '<=', date(year, 12, 31)),
        ])
        # Keep only payslips whose date_from falls in one of the selected months
        payslips = payslips.filtered(lambda p: p.date_from.month in month_numbers)

        # Create the Excel workbook in memory
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('FBR Tax Report')

        # Header format: blue background, white bold text (same style as the other reports)
        header_fmt = workbook.add_format({
            'bold': True, 'font_color': 'white', 'bg_color': '#4A7EBB',
            'border': 1, 'align': 'center', 'valign': 'vcenter'})
        # Main title format: bigger bold centered text
        title_fmt = workbook.add_format({'bold': True, 'align': 'center', 'font_size': 14})
        # Sub title format (month line): smaller bold centered text
        subtitle_fmt = workbook.add_format({'bold': True, 'align': 'center', 'font_size': 12})
        text_fmt = workbook.add_format({'border': 1})                            # Normal cell with border
        num_fmt = workbook.add_format({'border': 1, 'num_format': '#,##0'})      # Number cell like 36,364

        headers = ['S#', 'Payment Section', 'TaxPayer_NTN', 'TaxPayer_CNIC', 'TaxPayer_Name',
                   'TaxPayer_City', 'TaxPayer_Address', 'TaxPayer_Status', 'Taxable_Amount', 'Tax_Amount']

        # Row 0: main title merged across all columns
        sheet.merge_range(0, 0, 0, len(headers) - 1, 'FBR Tax Report', title_fmt)

        # Row 1: month line, e.g. "For the Month of October, November 2026"
        subtitle = 'For the Month of %s %s' % (', '.join(months.mapped('name')), year)
        sheet.merge_range(1, 0, 1, len(headers) - 1, subtitle, subtitle_fmt)

        # For auto column width: remember the longest value of every column
        widths = [len(h) for h in headers]
        for col, h in enumerate(headers):
            sheet.write(3, col, h, header_fmt)   # Header goes on row 3 (row 2 is a blank gap)

        row = 4          # Data starts from row 4 (rows 0-1 titles, row 2 gap, row 3 header)
        serial = 1       # S# counter
        for emp in employees:
            emp_slips = payslips.filtered(lambda p: p.employee_id == emp)  # This employee's payslips
            if not emp_slips:
                continue                          # No payslip means no row for this employee
            partner = emp.work_contact_id         # The employee's partner record (Odoo 19 field)

            # Sum the TAXABLE rule total across all selected payslips of this employee
            taxable = sum(emp_slips.mapped('line_ids').filtered(
                lambda l: l.code == 'TAXABLE').mapped('total'))
            # Same way, sum the WHT rule total; this is the tax amount
            tax = sum(emp_slips.mapped('line_ids').filtered(
                lambda l: l.code == 'WHT').mapped('total'))

            values = [
                serial,
                '149/3',                                       # Static value for every row
                partner.vat or '',                             # NTN from the partner
                emp.identification_id or '',                   # CNIC from the employee
                emp.name or '',
                emp.private_city or '',
                emp.private_street or '',
                'INDIVIDUAL' if partner.company_type == 'person' else 'COMPANY',
                taxable,
                tax,
            ]
            for col, val in enumerate(values):
                # Last two columns are numbers, so they get the number format
                sheet.write(row, col, val, num_fmt if col >= 9 else text_fmt)
                widths[col] = max(widths[col], len(str(val)))  # Track the longest value per column
            row += 1
            serial += 1

        for col, w in enumerate(widths):
            sheet.set_column(col, col, w + 3)    # Apply the width, +3 for a little padding

        workbook.close()                         # Finish the file; bytes are now ready in `output`

        # Store the file as an attachment so it can be downloaded
        attachment = self.env['ir.attachment'].create({
            'name': 'FBR Tax Report.xlsx',
            'type': 'binary',
            'datas': base64.b64encode(output.getvalue()),
            'res_model': self._name,
            'res_id': self.id,
        })
        return {
            'type': 'ir.actions.act_url',        # Tells the browser to open a URL
            'url': '/web/content/%s?download=true' % attachment.id,  # Starts the file download
            'target': 'self',
        }