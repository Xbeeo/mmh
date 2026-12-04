import base64
import io

import xlsxwriter

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_is_zero


class LoanBalanceReportWizard(models.TransientModel):
    _name = 'loan.balance.report.wizard'
    _description = 'Loan Balance Report Wizard'

    date_from = fields.Date(string='Date From', required=True, default=fields.Date.today)
    date_to = fields.Date(string='Date To', required=True, default=fields.Date.today)
    employee_ids = fields.Many2many(
        'hr.employee',
        'loan_balance_wizard_employee_rel',
        'wizard_id',
        'employee_id',
        string='Employees',
    )
    loan_type_id = fields.Many2one('loan.type', string='Loan Type')
    status = fields.Selection(
        [
            ('draft', 'Draft'),
            ('waiting_approval_1', 'Submitted'),
            ('approve', 'Approved'),
            ('refuse', 'Refused'),
            ('cancel', 'Cancelled'),
        ],
        string='Status',
    )

    def _get_report_data(self):
        """Build one report row per approved loan that matches the filters."""
        self.ensure_one()
        if self.date_from > self.date_to:
            raise UserError(_("Date From cannot be later than Date To."))

        # Read the selected employees with active_test off, otherwise archived
        # (inactive) employees are hidden from the many2many
        employees = self.with_context(active_test=False).employee_ids

        # Only approved loans whose loan date is inside the selected range
        domain = [
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
        ]
        if employees:
            domain.append(('employee_id', 'in', employees.ids))
        if self.loan_type_id:
            domain.append(('loan_type_id', '=', self.loan_type_id.id))
        # Status is optional: when it is empty, loans of every state are included
        if self.status:
            domain.append(('state', '=', self.status))

        loans = self.env['hr.loan'].search(domain)
        # Sort by employee name, then by loan date
        loans = loans.sorted(key=lambda loan: (loan.employee_id.name or '', loan.date))

        rows = []
        for loan in loans:
            employee = loan.employee_id
            # Paid when nothing is pending (float-safe comparison with the currency rounding)
            is_paid = float_is_zero(
                loan.balance_amount, precision_rounding=loan.currency_id.rounding or 0.01,
            )
            rows.append([
                len(rows) + 1,
                employee.employee_code or '',
                employee.name or '',
                employee.work_location_id.name or '',
                employee.department_id.name or '',
                employee.job_id.name or '',
                loan.reason or '',
                loan.loan_type_id.display_name or '',
                loan.date.strftime('%d/%m/%Y') if loan.date else '',
                loan.payment_date.strftime('%d/%m/%Y') if loan.payment_date else '',
                loan.loan_amount,
                loan.total_paid_amount,
                loan.balance_amount,
                'Paid' if is_paid else 'Pending',
            ])
        return rows

    def action_print_excel(self):
        self.ensure_one()
        rows = self._get_report_data()

        # Create the workbook in memory (nothing is written to disk)
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('Loan Balance')
        sheet.hide_gridlines(2)

        def make_format(**props):
            # Common font and vertical alignment for every format
            return workbook.add_format({'font_name': 'Calibri', 'valign': 'vcenter', **props})

        # Formats: blue header, plain cells, amounts, coloured status, total row
        title_fmt = make_format(bold=True, font_size=18, font_color='#1F4E78', align='center')
        info_fmt = make_format(bold=True, font_size=11)
        info_right_fmt = make_format(bold=True, font_size=11, align='right')
        header_fmt = make_format(
            bold=True, font_color='#FFFFFF', bg_color='#1F4E78', border=1, align='center',
        )
        cell_fmt = make_format(border=1, align='center')
        amount_fmt = make_format(border=1, align='right', num_format='#,##0.00')
        status_fmts = {
            'Paid': make_format(
                border=1, align='center', font_color='#006100', bg_color='#C6EFCE',
            ),
            'Pending': make_format(
                border=1, align='center', font_color='#9C5700', bg_color='#FFEB9C',
            ),
        }
        total_fmt = make_format(
            bold=True, font_color='#1F4E78', bg_color='#DDEBF7', border=1, align='center',
        )
        total_amount_fmt = make_format(
            bold=True, font_color='#1F4E78', bg_color='#DDEBF7', border=1,
            align='right', num_format='#,##0.00',
        )

        headers = [
            'S#', 'Employee Code', 'Employee Name', 'Station', 'Department',
            'Designation', 'Description', 'Loan Type', 'Loan Date',
            'Repayment Start Date', 'Loan Amount', 'Amount Repaid', 'Amount Pending',
            'Status',
        ]
        last_col = len(headers) - 1
        # Columns holding amounts (Loan Amount, Amount Repaid, Amount Pending)
        amount_cols = (10, 11, 12)
        status_col = last_col
        # Start every column width from the header length; it grows with the data
        col_widths = [len(header) for header in headers]

        # Title row
        sheet.set_row(0, 32)
        sheet.merge_range(0, 0, 0, last_col, 'Loan Balance Report', title_fmt)
        # Date From (left) and Date To (right)
        sheet.merge_range(
            1, 0, 1, 2, 'Date From: %s' % self.date_from.strftime('%d/%m/%Y'), info_fmt,
        )
        sheet.merge_range(
            1, last_col - 2, 1, last_col,
            'Date To: %s' % self.date_to.strftime('%d/%m/%Y'), info_right_fmt,
        )
        # Loan Type (left) and Status (right) filters
        status_label = dict(self._fields['status'].selection).get(self.status, 'All')
        sheet.merge_range(
            2, 0, 2, 2, 'Loan Type: %s' % (self.loan_type_id.name or 'All'), info_fmt,
        )
        sheet.merge_range(
            2, last_col - 2, 2, last_col, 'Status: %s' % status_label, info_right_fmt,
        )

        # Column header row
        header_row = 4
        sheet.set_row(header_row, 24)
        for col, header in enumerate(headers):
            sheet.write(header_row, col, header, header_fmt)

        # Data rows: one row per loan, and keep the totals of the amount columns
        row = header_row + 1
        totals = {col: 0.0 for col in amount_cols}
        for line in rows:
            for col, value in enumerate(line):
                if col in amount_cols:
                    fmt = amount_fmt
                    totals[col] += value
                    text = '{:,.2f}'.format(value)
                elif col == status_col:
                    fmt = status_fmts.get(value, cell_fmt)
                    text = str(value)
                else:
                    fmt = cell_fmt
                    text = str(value)
                sheet.write(row, col, value, fmt)
                # Remember the longest text of each column for auto width
                col_widths[col] = max(col_widths[col], len(text))
            row += 1

        # Total row at the bottom (remove this block if you do not want it)
        if rows:
            sheet.merge_range(row, 0, row, amount_cols[0] - 1, 'Total', total_fmt)
            for col in amount_cols:
                sheet.write(row, col, totals[col], total_amount_fmt)
                col_widths[col] = max(col_widths[col], len('{:,.2f}'.format(totals[col])))
            sheet.write(row, status_col, '', total_fmt)

        # Auto-fit: set each column width to its longest text (plus some padding)
        for col, width in enumerate(col_widths):
            sheet.set_column(col, col, width + 3)
        # Keep the header row and the first 3 columns visible while scrolling
        sheet.freeze_panes(header_row + 1, 3)
        # Print settings: landscape, fit all columns on one page width
        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
        workbook.close()

        # Save the file as an attachment and return a download link
        file_name = 'Loan_Balance_Report_%s_to_%s.xlsx' % (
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