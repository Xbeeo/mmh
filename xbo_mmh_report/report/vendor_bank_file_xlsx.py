from odoo import models


class VendorBankFileXlsx(models.AbstractModel):
    _name = 'report.xbo_mmh_report.report_vendor_bank_file_xlsx'
    _inherit = 'report.report_xlsx.abstract'
    _description = 'Vendor Bank File Excel'

    def generate_xlsx_report(self, workbook, data, wizards):
        wizard = wizards[:1]
        report_data = wizard._get_vendor_bank_file_data()

        sheet = workbook.add_worksheet('Vendor Bank File')

        title_format = workbook.add_format({
            'bold': True,
            'font_size': 14,
            'align': 'center',
        })

        subtitle_format = workbook.add_format({
            'bold': True,
            'font_size': 11,
            'align': 'center',
        })

        header_format = workbook.add_format({
            'bold': True,
            'align': 'center',
            'bottom': 1,
        })

        text_format = workbook.add_format()
        amount_format = workbook.add_format({
            'num_format': '#,##0.00',
            'align': 'right',
        })

        total_format = workbook.add_format({
            'bold': True,
            'num_format': '#,##0.00',
            'top': 1,
            'align': 'right',
        })

        sheet.set_column('A:A', 22)
        sheet.set_column('B:B', 25)
        sheet.set_column('C:C', 35)
        sheet.set_column('D:D', 18)
        sheet.set_column('E:E', 25)

        sheet.merge_range(
            'A1:E1', report_data['company'].name or '', title_format
        )
        sheet.merge_range('A2:E2', 'BI-Tahir.MMH', subtitle_format)
        sheet.merge_range(
            'A3:E3',
            'As of ' + report_data['date_to'].strftime('%B %d, %Y'),
            subtitle_format,
        )

        sheet.write(
            'A4',
            report_data['print_datetime'].strftime('%I:%M %p')
        )
        sheet.write(
            'A5',
            report_data['print_datetime'].strftime('%d-%m-%y')
        )
        sheet.write('A6', 'Accrual Basis')

        sheet.merge_range('A8:E8', 'Banks', subtitle_format)

        headers = [
            'Name Fax #',
            'Name Account #',
            'Name',
            'Credit',
            'Memo',
        ]

        for col, header in enumerate(headers):
            sheet.write(9, col, header, header_format)

        row = 10

        for line in report_data['lines']:
            sheet.write(row, 0, line['bic'], text_format)
            sheet.write(row, 1, line['account_number'], text_format)
            sheet.write(row, 2, line['vendor_name'], text_format)
            sheet.write_number(row, 3, line['credit'], amount_format)
            sheet.write(row, 4, line['memo'], text_format)
            row += 1

        sheet.write(row, 2, 'Total Credit', total_format)
        sheet.write_number(
            row, 3, report_data['total_credit'], total_format
        )