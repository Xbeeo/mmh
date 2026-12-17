from odoo import fields, models, _
from odoo.exceptions import UserError


class VendorBankFileWizard(models.TransientModel):
    _name = 'vendor.bank.file.wizard'
    _description = 'Vendor Bank File Wizard'

    date_from = fields.Date(string='Date From', required=True)
    date_to = fields.Date(string='Date To', required=True)
    partner_ids = fields.Many2many(
        'res.partner',
        string='Vendors',
        domain=[('supplier_rank', '>', 0)]
    )

    def _get_vendor_bank_file_data(self):
        self.ensure_one()

        if self.date_from > self.date_to:
            raise UserError(_("Date From cannot be greater than Date To."))

        domain = [
            ('payment_type', '=', 'outbound'),
            ('state', '=', 'paid'),
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
        ]

        if self.partner_ids:
            domain.append(('partner_id', 'in', self.partner_ids.ids))

        payment = self.env['account.payment'].search(
            domain,
            order='partner_id, date, id'
        )

        lines = []
        total_credit = 0.0

        for bill in payment:
            vendor = bill.partner_id
            bank_account = vendor.bank_ids[:1]

            amount = bill.amount

            lines.append({
                'bic': (
                    bank_account.bank_id.bic
                    if bank_account and bank_account.bank_id
                    else ''
                ),
                'account_number': (
                    bank_account.acc_number if bank_account else ''
                ),
                'vendor_name': vendor.name or '',
                'credit': amount,
                'memo': bill.memo or '',
            })

            total_credit += amount

        return {
            'lines': lines,
            'total_credit': total_credit,
            'date_from': self.date_from,
            'date_to': self.date_to,
            'company': self.env.company,
            'print_datetime': fields.Datetime.now(),
        }

    def action_print_pdf(self):
        return self.env.ref(
            'xbo_mmh_report.action_vendor_bank_file_pdf'
        ).report_action(self)

    def action_print_excel(self):
        return self.env.ref(
            'xbo_mmh_report.action_vendor_bank_file_xlsx'
        ).report_action(self)