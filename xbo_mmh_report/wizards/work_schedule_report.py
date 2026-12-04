
import base64
import io

import xlsxwriter

from odoo import _, fields, models
from odoo.exceptions import UserError


MONTH_SELECTION = [
    ('1', 'January'),
    ('2', 'February'),
    ('3', 'March'),
    ('4', 'April'),
    ('5', 'May'),
    ('6', 'June'),
    ('7', 'July'),
    ('8', 'August'),
    ('9', 'September'),
    ('10', 'October'),
    ('11', 'November'),
    ('12', 'December'),
]


class WorkScheduleReportWizard(models.TransientModel):
    _name = 'work.schedule.report.wizard'
    _description = 'Work Schedule Report Wizard'

    month = fields.Selection(
        selection=MONTH_SELECTION,
        string='Month',
        required=True,
    )

    year = fields.Selection(
        selection='_get_year_selection',
        string='Year',
        required=True,
        default=lambda self: str(fields.Date.today().year),
    )

    employee_ids = fields.Many2many(
        'hr.employee',
        'work_schedule_report_employee_rel',
        'wizard_id',
        'employee_id',
        string='Employees',
    )

    def _get_year_selection(self):
        current_year = fields.Date.today().year
        return [
            (str(year), str(year))
            for year in range(current_year - 10, current_year + 6)
        ]

    def action_print_excel(self):
        self.ensure_one()

        domain = [
            ('month', '=', self.month),
            ('year', '=', int(self.year)),
        ]

        # Employees selected hon to sirf unka data
        if self.employee_ids:
            domain.append(
                ('employee_id', 'in', self.employee_ids.ids)
            )

        histories = self.env['hr.employee.calendar.history'].search(
            domain,
            order='employee_id, id'
        )

        if not histories:
            raise UserError(
                _("No work schedule history found for the selected Month and Year.")
            )

        output = io.BytesIO()

        workbook = xlsxwriter.Workbook(
            output,
            {'in_memory': True}
        )

        sheet = workbook.add_worksheet('Work Schedule')

        sheet.hide_gridlines(2)

        def make_format(**props):
            return workbook.add_format({
                'font_name': 'Calibri',
                'valign': 'vcenter',
                **props,
            })

        # Report formats
        title_fmt = make_format(
            bold=True,
            font_size=18,
            font_color='#FFFFFF',
            bg_color='#1F4E78',
            align='center',
            valign='vcenter',
        )

        info_fmt = make_format(
            bold=True,
            font_size=11,
            font_color='#1F1F1F',
            bg_color='#DDEBF7',
            border=1,
            align='left',
        )

        header_fmt = make_format(
            bold=True,
            font_size=11,
            font_color='#FFFFFF',
            bg_color='#1F4E78',
            border=1,
            align='center',
            valign='vcenter',
            text_wrap=True,
        )

        cell_fmt = make_format(
            font_size=10,
            border=1,
            align='center',
        )

        employee_fmt = make_format(
            font_size=10,
            border=1,
            align='left',
        )

        schedule_fmt = make_format(
            font_size=10,
            border=1,
            align='left',
            font_color='#1F4E78',
        )

        headers = [
            'S#',
            'E.Code',
            'P.Code',
            'Employee Name',
            'Station',
            'Department',
            'Designation',
            'Schedule Name',
        ]

        last_col = len(headers) - 1

        # Title
        sheet.merge_range(
            0, 0, 0, last_col,
            'Work Schedule Report',
            title_fmt,
        )

        sheet.set_row(0, 35)

        # Month and Year
        month_label = dict(MONTH_SELECTION).get(self.month, '')

        sheet.merge_range(
            1, 0, 1, 3,
            'Month: %s' % month_label,
            info_fmt,
        )

        sheet.merge_range(
            1, 4, 1, last_col,
            'Year: %s' % self.year,
            info_fmt,
        )

        sheet.set_row(1, 25)

        # Column headers
        header_row = 3

        for col, header in enumerate(headers):
            sheet.write(header_row, col, header, header_fmt)

        sheet.set_row(header_row, 28)

        # Data rows
        col_widths = [len(header) for header in headers]

        row = header_row + 1

        for index, history in enumerate(histories, start=1):

            employee = history.employee_id

            values = [
                index,
                employee.employee_code or '',
                employee.pin or '',
                employee.name or '',
                employee.work_location_id.display_name or '',
                employee.department_id.display_name or '',
                employee.job_id.display_name or '',
                history.new_calendar_id.display_name or '',
            ]

            for col, value in enumerate(values):

                if col == 3:
                    fmt = employee_fmt
                elif col == 7:
                    fmt = schedule_fmt
                else:
                    fmt = cell_fmt

                sheet.write(row, col, value, fmt)

                col_widths[col] = max(
                    col_widths[col],
                    len(str(value))
                )

            sheet.set_row(row, 22)
            row += 1

        # Automatic column width
        for col, width in enumerate(col_widths):
            sheet.set_column(
                col,
                col,
                min(width + 4, 55)
            )

        # Excel usability
        sheet.freeze_panes(header_row + 1, 0)

        sheet.autofilter(
            header_row,
            0,
            row - 1,
            last_col,
        )

        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
        sheet.set_margins(0.25, 0.25, 0.5, 0.5)

        workbook.close()

        file_name = 'Work_Schedule_Report_%s_%s.xlsx' % (
            month_label,
            self.year,
        )

        attachment = self.env['ir.attachment'].create({
            'name': file_name,
            'type': 'binary',
            'datas': base64.b64encode(output.getvalue()),
            'mimetype': (
                'application/vnd.openxmlformats-officedocument.'
                'spreadsheetml.sheet'
            ),
        })

        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'self',
        }
