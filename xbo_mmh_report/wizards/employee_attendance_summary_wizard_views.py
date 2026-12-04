
import io
import base64
from datetime import datetime, time, timedelta

import pytz
import xlsxwriter

from odoo import fields, models
from odoo.exceptions import UserError


GRACE_MINUTES = 15
EMP_CODE_FIELD = 'employee_code'
SHORT_TOLERANCE = 0.0


class EmployeeAttendanceSummaryWizard(models.TransientModel):
    _name = 'employee.attendance.summary.wizard'
    _description = 'Employee Attendance Summary Wizard'

    date_from = fields.Date(
        string='Date From',
        required=True,
        default=fields.Date.today
    )
    date_to = fields.Date(
        string='Date To',
        required=True,
        default=fields.Date.today
    )
    employee_ids = fields.Many2many(
        'hr.employee',
        string='Employees'
    )

    def _get_calendar_info(self, calendar, cache):
        """Return working weekdays, public holidays and hours per day."""

        if not calendar:
            return set(), set(), 0.0

        if calendar.id in cache:
            return cache[calendar.id]

        weekdays = {
            int(a.dayofweek)
            for a in calendar.attendance_ids
            if not a.display_type
        }

        holidays = set()

        hol_records = self.env['resource.calendar.leaves'].search([
            ('resource_id', '=', False),
            ('calendar_id', 'in', [False, calendar.id]),
            ('date_from', '<=', datetime.combine(
                self.date_to, datetime.max.time()
            )),
            ('date_to', '>=', datetime.combine(
                self.date_from, datetime.min.time()
            )),
        ])

        for hol in hol_records:
            start = fields.Datetime.context_timestamp(
                self, hol.date_from
            ).date()

            end = fields.Datetime.context_timestamp(
                self, hol.date_to
            ).date()

            day = start
            while day <= end:
                holidays.add(day)
                day += timedelta(days=1)

        cache[calendar.id] = (
            weekdays,
            holidays,
            calendar.hours_per_day
        )

        return cache[calendar.id]

    def _get_working_dates(self, emp, calendar, tz):
        working_dates = set()

        if not calendar:
            return working_dates

        range_start = tz.localize(
            datetime.combine(self.date_from, time.min)
        )

        range_end = tz.localize(
            datetime.combine(
                self.date_to + timedelta(days=1),
                time.min
            )
        )

        intervals_by_resource = calendar._work_intervals_batch(
            range_start,
            range_end,
            resources=emp.resource_id,
            tz=tz
        )

        intervals = intervals_by_resource.get(emp.resource_id.id)

        if not intervals:
            intervals = intervals_by_resource.get(False)

        for interval in intervals or []:
            start = interval[0]

            if not start.tzinfo:
                start = pytz.UTC.localize(start)

            start = start.astimezone(tz)
            working_dates.add(start.date())

        return working_dates

    def _get_scheduled_starts(self, emp, calendar, tz):
        starts = {}

        if not calendar:
            return starts

        range_start = tz.localize(
            datetime.combine(self.date_from, time.min)
        )

        range_end = tz.localize(
            datetime.combine(
                self.date_to + timedelta(days=1),
                time.min
            )
        )

        by_resource = calendar._work_intervals_batch(
            range_start,
            range_end,
            resources=emp.resource_id,
            tz=tz
        )

        intervals = by_resource.get(emp.resource_id.id)

        if not intervals:
            intervals = by_resource.get(False)

        for interval in intervals or []:
            start = interval[0]

            if not start.tzinfo:
                start = pytz.UTC.localize(start)

            start = start.astimezone(tz)

            day_key = start.date()

            if day_key not in starts or start < starts[day_key]:
                starts[day_key] = start

        return starts

    def action_print(self):
        self.ensure_one()

        if self.date_from > self.date_to:
            raise UserError(
                "Date From cannot be after Date To."
            )

        employees = (
            self.employee_ids
            or self.env['hr.employee'].search([
                ('active', '=', True)
            ])
        )

        employees = employees.sorted('name')

        today = fields.Date.context_today(self)

        # Attendance records
        dt_start = (
            datetime.combine(
                self.date_from,
                datetime.min.time()
            ) - timedelta(days=1)
        )

        dt_end = (
            datetime.combine(
                self.date_to,
                datetime.max.time()
            ) + timedelta(days=1)
        )

        attendances = self.env['hr.attendance'].search([
            ('employee_id', 'in', employees.ids),
            ('check_in', '>=', dt_start),
            ('check_in', '<=', dt_end),
        ])

        att_by_emp = {}

        for att in attendances:
            att_by_emp.setdefault(
                att.employee_id.id, []
            ).append(att)

        # Approved leaves
        leaves = self.env['hr.leave'].search([
            ('employee_id', 'in', employees.ids),
            ('state', '=', 'validate'),
            ('request_date_from', '<=', self.date_to),
            ('request_date_to', '>=', self.date_from),
        ])

        leave_map = {}

        for leave in leaves:
            value = (
                0.5
                if (
                    leave.request_date_from == leave.request_date_to
                    and leave.number_of_days < 1
                )
                else 1.0
            )

            day = max(
                leave.request_date_from,
                self.date_from
            )

            end = min(
                leave.request_date_to,
                self.date_to
            )

            emp_leaves = leave_map.setdefault(
                leave.employee_id.id, {}
            )

            while day <= end:
                emp_leaves[day] = max(
                    emp_leaves.get(day, 0),
                    value
                )
                day += timedelta(days=1)

        # Excel workbook
        output = io.BytesIO()

        workbook = xlsxwriter.Workbook(
            output,
            {'in_memory': True}
        )

        sheet = workbook.add_worksheet(
            'Attendance Summary'
        )

        header_fmt = workbook.add_format({
            'bold': True,
            'font_color': 'white',
            'bg_color': '#4A7EBB',
            'border': 1,
            'align': 'center',
            'valign': 'vcenter'
        })

        group_fmt = workbook.add_format({
            'bold': True,
            'border': 1,
            'align': 'center'
        })

        company_fmt = workbook.add_format({
            'bold': True,
            'align': 'center',
            'font_size': 14
        })

        title_fmt = workbook.add_format({
            'bold': True,
            'align': 'center',
            'font_size': 12
        })

        text_fmt = workbook.add_format({
            'border': 1
        })

        num_fmt = workbook.add_format({
            'border': 1,
            'align': 'center',
            'num_format': 'General;-General;"-"'
        })

        headers = [
            'Employee Name',
            'TotalPresent',
            'TotalAbsent',
            'TotalLeave',
            'PresentOnHoliday',
            'OffDays',
            'GazettedHoliday',
            'HalfDay',
            'ShortDay',
            'Late'
        ]

        last_col = len(headers) - 1

        sheet.merge_range(
            0, 0, 0, last_col,
            self.env.company.name,
            company_fmt
        )

        sheet.merge_range(
            1, 0, 1, last_col,
            'Employee Attendance Summary',
            title_fmt
        )

        sheet.merge_range(
            2, 0, 2, last_col,
            '%s to %s' % (
                self.date_from.strftime('%d/%m/%y'),
                self.date_to.strftime('%d/%m/%y')
            ),
            title_fmt
        )

        sheet.merge_range(
            3, 1, 3, 6,
            'attendance',
            group_fmt
        )

        widths = [len(h) for h in headers]

        for col, header in enumerate(headers):
            sheet.write(4, col, header, header_fmt)

        calendar_cache = {}
        row = 5

        for emp in employees:

            calendar = (
                emp.resource_calendar_id
                or emp.company_id.resource_calendar_id
            )

            weekdays, holidays, hours_per_day = (
                self._get_calendar_info(
                    calendar,
                    calendar_cache
                )
            )

            # Employee timezone
            tz = pytz.timezone(
                emp.tz
                or (calendar.tz if calendar else False)
                or 'UTC'
            )

            # Attendance grouped by local date
            emp_att = {}

            for att in att_by_emp.get(emp.id, []):

                local_day = (
                    pytz.UTC.localize(
                        att.check_in
                    ).astimezone(tz).date()
                )

                if self.date_from <= local_day <= self.date_to:
                    emp_att.setdefault(
                        local_day, []
                    ).append(att)

            emp_leave = leave_map.get(emp.id, {})

            # Working dates
            working_dates = self._get_working_dates(
                emp,
                calendar,
                tz
            )

            # First scheduled start of each working day
            scheduled_starts = self._get_scheduled_starts(
                emp,
                calendar,
                tz
            )

            present = 0.0
            absent = 0.0
            leave_days = 0.0
            present_holiday = 0.0

            off_days = 0
            gazetted = 0
            half_days = 0
            short_days = 0
            late = 0

            day = self.date_from

            while day <= self.date_to:

                is_off = day.weekday() not in weekdays

                is_gazetted = (
                    not is_off and day in holidays
                )

                non_working = (
                    is_off or day in holidays
                )

                day_atts = emp_att.get(day, [])

                leave_value = emp_leave.get(day, 0)

                if is_off:
                    off_days += 1

                elif is_gazetted:
                    gazetted += 1

                if day_atts:

                    if non_working:
                        present_holiday += 1

                    else:
                        present += max(
                            0.0,
                            1 - leave_value
                        )

                        worked = sum(
                            a.worked_hours
                            for a in day_atts
                        )

                        if (
                            hours_per_day
                            and all(a.check_out for a in day_atts)
                        ):

                            if worked <= hours_per_day / 2:
                                half_days += 1

                            elif worked < (
                                hours_per_day - SHORT_TOLERANCE
                            ):
                                short_days += 1

                    # Late calculation
                    if day in scheduled_starts:

                        first_in = pytz.UTC.localize(
                            min(
                                a.check_in
                                for a in day_atts
                            )
                        ).astimezone(tz)

                        if first_in > (
                            scheduled_starts[day]
                            + timedelta(minutes=GRACE_MINUTES)
                        ):
                            late += 1

                else:
                    # Absent calculation
                    if day in working_dates and day <= today:
                        absent += 1 - leave_value

                # Approved leave on working days
                if not non_working:
                    leave_days += leave_value

                day += timedelta(days=1)

            code = (
                emp[EMP_CODE_FIELD]
                if EMP_CODE_FIELD in emp._fields
                else False
            )

            name = (
                '(%s) %s' % (code, emp.name)
                if code
                else emp.name
            )

            values = [
                name,
                present,
                absent,
                leave_days,
                present_holiday,
                off_days,
                gazetted,
                half_days,
                short_days,
                late
            ]

            for col, val in enumerate(values):

                sheet.write(
                    row,
                    col,
                    val,
                    text_fmt if col == 0 else num_fmt
                )

                widths[col] = max(
                    widths[col],
                    len(str(val))
                )

            row += 1

        # Auto column width
        for col, width in enumerate(widths):
            sheet.set_column(
                col,
                col,
                width + 3
            )

        workbook.close()

        # Create attachment
        attachment = self.env['ir.attachment'].create({
            'name': 'Employee Attendance Summary.xlsx',
            'type': 'binary',
            'datas': base64.b64encode(
                output.getvalue()
            ),
            'res_model': self._name,
            'res_id': self.id,
        })

        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'self',
        }
