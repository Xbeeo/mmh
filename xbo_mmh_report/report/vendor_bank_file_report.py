from odoo import api, models


class VendorBankFilePdfReport(models.AbstractModel):
    _name = 'report.xbo_mmh_report.report_vendor_bank_file_document'
    _description = 'Vendor Bank File PDF Report'

    @api.model
    def _get_report_values(self, docids, data=None):
        wizard = self.env['vendor.bank.file.wizard'].browse(docids)

        return {
            'doc_ids': docids,
            'doc_model': 'vendor.bank.file.wizard',
            'docs': wizard,
            'data': wizard._get_vendor_bank_file_data(),
        }