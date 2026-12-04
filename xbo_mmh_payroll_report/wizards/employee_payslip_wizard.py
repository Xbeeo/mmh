# -*- coding: utf-8 -*-

import pytz

from datetime import datetime, time, timedelta

from odoo import models, fields, api
from odoo.exceptions import ValidationError

ATTENDANCE_COLUMNS = [
    'Total Present',
    'Total Absent',
    'Total Leave',
    'Present On Holiday',
    'Off Days',
    'Gazetted Holiday',
    'Half Day',
    'Short Day',
    'Late',
]

GRACE_MINUTES = 15
SHORT_TOLERANCE = 0.0


class EmplyeePayslipWizard(models.TransientModel):
    _name = "employee.payslip.wizard"
    _description = "Employee Payslip Wizard"

    date_from = fields.Date(string='Date From', required=True)
    date_to = fields.Date(string='Date To', required=True)

    department_id = fields.Many2one(
        'hr.department',
        string='Department'
    )

    employee_id = fields.Many2many(
        comodel_name="hr.employee",
        string="Employees",
        domain="[('department_id','=',department_id)]"
    )

    def action_print_payslip(self):
        self.ensure_one()

        if self.date_from > self.date_to:
            raise ValidationError(
                'Date From cannot be greater than Date To!'
            )

        datas = {
            'date_from': self.date_from,
            'date_to': self.date_to,
            'employee_id': self.employee_id.ids,
            'department_id': self.department_id.id,
        }

        if self.employee_id:
            employee_ids = self.employee_id.ids

        elif self.department_id:
            employee_ids = self.env['hr.employee'].search([
                ('department_id', '=', self.department_id.id)
            ]).ids

        else:
            employee_ids = self.env['hr.employee'].search([]).ids

        pay_slips = self.env['hr.payslip'].search([
            ('date_from', '>=', self.date_from),
            ('date_to', '<=', self.date_to),
            ('employee_id', 'in', employee_ids),
            ('state', '=', 'done')
        ])

        if pay_slips:
            return self.env.ref(
                'xbo_mmh_payroll_report.action_employee_payslip_report'
            ).report_action(self, datas)

        raise ValidationError('No Record Found!')


class action_employee_payslip_report(models.AbstractModel):
    _name = 'report.xbo_mmh_payroll_report.employee_payslip_report_template'
    _description = 'Employee Payslip Report'

    # ---------------------------------------------------------
    # Calendar Information
    # ---------------------------------------------------------

    def _get_calendar_info(self, calendar, date_from, date_to, cache):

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
                date_to, datetime.max.time()
            )),
            ('date_to', '>=', datetime.combine(
                date_from, datetime.min.time()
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

    # ---------------------------------------------------------
    # Working Dates
    # ---------------------------------------------------------

    def _get_working_dates(self, emp, calendar, tz, date_from, date_to):

        working_dates = set()

        if not calendar:
            return working_dates

        range_start = tz.localize(
            datetime.combine(date_from, time.min)
        )

        range_end = tz.localize(
            datetime.combine(
                date_to + timedelta(days=1),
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

    # ---------------------------------------------------------
    # Scheduled Start Times
    # ---------------------------------------------------------

    def _get_scheduled_starts(self, emp, calendar, tz, date_from, date_to):

        starts = {}

        if not calendar:
            return starts

        range_start = tz.localize(
            datetime.combine(date_from, time.min)
        )

        range_end = tz.localize(
            datetime.combine(
                date_to + timedelta(days=1),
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

    # ---------------------------------------------------------
    # Employee Attendance Summary
    # ---------------------------------------------------------

    def _get_employee_attendance_summary(
            self, emp, date_from, date_to, calendar_cache
    ):

        calendar = (
                emp.resource_calendar_id
                or emp.company_id.resource_calendar_id
        )

        weekdays, holidays, hours_per_day = self._get_calendar_info(
            calendar,
            date_from,
            date_to,
            calendar_cache
        )

        tz = pytz.timezone(
            emp.tz
            or (calendar.tz if calendar else False)
            or 'UTC'
        )

        # Attendance records
        dt_start = (
                datetime.combine(date_from, time.min)
                - timedelta(days=1)
        )

        dt_end = (
                datetime.combine(date_to, time.max)
                + timedelta(days=1)
        )

        attendances = self.env['hr.attendance'].search([
            ('employee_id', '=', emp.id),
            ('check_in', '>=', dt_start),
            ('check_in', '<=', dt_end),
        ])

        emp_att = {}

        for att in attendances:

            check_in = fields.Datetime.to_datetime(att.check_in)

            if not check_in.tzinfo:
                check_in = pytz.UTC.localize(check_in)
            else:
                check_in = check_in.astimezone(pytz.UTC)

            local_day = check_in.astimezone(tz).date()

            if date_from <= local_day <= date_to:
                emp_att.setdefault(local_day, []).append(att)

        # Approved leaves
        leaves = self.env['hr.leave'].search([
            ('employee_id', '=', emp.id),
            ('state', '=', 'validate'),
            ('request_date_from', '<=', date_to),
            ('request_date_to', '>=', date_from),
        ])

        emp_leave = {}

        for leave in leaves:

            value = (
                0.5
                if (
                        leave.request_date_from == leave.request_date_to
                        and leave.number_of_days < 1
                )
                else 1.0
            )

            day = max(leave.request_date_from, date_from)
            end = min(leave.request_date_to, date_to)

            while day <= end:
                emp_leave[day] = max(
                    emp_leave.get(day, 0),
                    value
                )

                day += timedelta(days=1)

        # Working dates
        working_dates = self._get_working_dates(
            emp,
            calendar,
            tz,
            date_from,
            date_to
        )

        # Scheduled start times
        scheduled_starts = self._get_scheduled_starts(
            emp,
            calendar,
            tz,
            date_from,
            date_to
        )

        today = fields.Date.context_today(self)

        present = 0.0
        absent = 0.0
        leave_days = 0.0
        present_holiday = 0.0

        off_days = 0
        gazetted = 0
        half_days = 0
        short_days = 0
        late = 0

        day = date_from

        while day <= date_to:

            is_off = day.weekday() not in weekdays

            is_gazetted = (
                    not is_off and day in holidays
            )

            non_working = is_off or day in holidays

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

                    first_check_in = min(
                        a.check_in for a in day_atts
                    )

                    first_check_in = fields.Datetime.to_datetime(
                        first_check_in
                    )

                    if not first_check_in.tzinfo:
                        first_check_in = pytz.UTC.localize(
                            first_check_in
                        )
                    else:
                        first_check_in = first_check_in.astimezone(
                            pytz.UTC
                        )

                    first_check_in = first_check_in.astimezone(tz)

                    if first_check_in > (
                            scheduled_starts[day]
                            + timedelta(minutes=GRACE_MINUTES)
                    ):
                        late += 1

            else:

                if day in working_dates and day <= today:
                    absent += 1 - leave_value

            if not non_working:
                leave_days += leave_value

            day += timedelta(days=1)

        return {
            'Total Present': present,
            'Total Absent': absent,
            'Total Leave': leave_days,
            'Present On Holiday': present_holiday,
            'Off Days': off_days,
            'Gazetted Holiday': gazetted,
            'Half Day': half_days,
            'Short Day': short_days,
            'Late': late,
        }

    # ---------------------------------------------------------
    # Payslip Report
    # ---------------------------------------------------------

    @api.model
    def _get_report_values(self, docids, data):

        employee_ids = data['employee_id']
        department_id = data['department_id']

        date_from = fields.Date.to_date(data['date_from'])
        date_to = fields.Date.to_date(data['date_to'])

        if employee_ids:
            employee_ids = employee_ids

        elif department_id:
            employee_ids = self.env['hr.employee'].search([
                ('department_id', '=', department_id)
            ]).ids

        else:
            employee_ids = self.env['hr.employee'].search([]).ids

        pay_slips = self.env['hr.payslip'].search([
            ('date_from', '>=', date_from),
            ('date_to', '<=', date_to),
            ('employee_id', 'in', employee_ids),
            ('state', '=', 'done')
        ])

        rule_ids = self.env['hr.payslip.line'].search(
            [('slip_id', 'in', pay_slips.ids)],
            order='sequence asc'
        ).mapped('salary_rule_id')

        rules_list = rule_ids.ids

        # Employee Name already exists.
        # Attendance columns are added after Employee Name.
        rule_names = []
        gross_found = False
        for rule in self.env['hr.salary.rule'].search(
                [('id', 'in', rules_list)], order='sequence asc'):
            rule_names.append(rule.name)  # Normal rule column
            if rule.code == 'GROSS':  # Rule code of Gross, as seen in the payslip
                rule_names.append('Absent Deduction')
                gross_found = True
        if not gross_found:
            rule_names.append('Absent Deduction')  # No GROSS rule in these payslips: add the column at the end

        code_names = [
                         'Employee Code',
                         'Employee Name',
                     ] + ATTENDANCE_COLUMNS + [
                         'Department',
                         'Contact #',
                         'Joining Date',
                         # 'Gross Salary',
                     ] + rule_names

        department_wise = pay_slips.read_group(
            [
                ('date_from', '>=', date_from),
                ('date_from', '<=', date_to),
                ('employee_id', 'in', employee_ids),
                ('state', '=', 'done')
            ],
            fields=['department_id'],
            groupby=['department_id']
        )

        payslips = []

        calendar_cache = {}

        # Grand attendance totals
        attendance_grand_total = {
            column: 0.0
            for column in ATTENDANCE_COLUMNS
        }

        absent_deduction_grand_total = 0.0

        for emp_group in department_wise:

            employees = pay_slips.search(
                emp_group['__domain']
            )

            if employees:
                payslips.append({
                    'dept_name': employees[0].employee_id.department_id.name
                })

            # Department attendance totals
            attendance_dept_total = {
                column: 0.0
                for column in ATTENDANCE_COLUMNS
            }

            absent_deduction_dept_total = 0.0

            for pay in employees:

                first_contract_obj = self.env['hr.version'].search([
                    ('employee_id', '=', pay.employee_id.id)
                ], order='id asc', limit=1)

                latest_contract_obj = self.env['hr.version'].search([
                    ('employee_id', '=', pay.employee_id.id)
                ], order='id asc', limit=1)

                # Employee attendance summary
                attendance_details = self._get_employee_attendance_summary(
                    pay.employee_id,
                    date_from,
                    date_to,
                    calendar_cache
                )

                salary_details = {
                    'Employee Code': pay.employee_id.pin,
                    'Employee Name': pay.employee_id.name,

                    **attendance_details,

                    'Department': pay.employee_id.department_id.name,
                    'Contact #': pay.employee_id.private_phone,
                    'Joining Date': first_contract_obj.date_start,
                    # 'Gross Salary': latest_contract_obj.gross_salary,

                    'Employee_wise': True,
                }

                # Department attendance totals
                for column in ATTENDANCE_COLUMNS:
                    attendance_dept_total[column] += (
                        attendance_details[column]
                    )

                    attendance_grand_total[column] += (
                        attendance_details[column]
                    )

                # Salary rules
                for rule in rule_ids:
                    value = self.env['hr.payslip.line'].search(
                        [
                            ('salary_rule_id', '=', rule.id),
                            ('slip_id', '=', pay.id)
                        ]
                    ).total or 0.0

                    salary_details[rule.name] = (
                        "{0:,.1f}".format(value)
                    )
                # Absent Deduction = employee wage - amount of the BASIC SALARY rule of this payslip
                basic_amount = sum(
                    pay.line_ids.filtered(lambda l: l.code == 'BASIC').mapped('total')
                )
                absent_deduction = pay.employee_id.wage - basic_amount

                salary_details['Absent Deduction'] = "{0:,.1f}".format(absent_deduction)

                # Add to the department and grand totals
                absent_deduction_dept_total += absent_deduction
                absent_deduction_grand_total += absent_deduction
                payslips.append(salary_details)

            # Department subtotal
            dept_details = {}

            dept_details['Employee Code'] = 'Dep Total'

            for column in ATTENDANCE_COLUMNS:
                dept_details[column] = attendance_dept_total[column]

            for total in rule_ids:
                value = sum(
                    self.env['hr.payslip.line'].search([
                        ('salary_rule_id', '=', total.id),
                        ('slip_id', 'in', employees.ids)
                    ]).mapped('total')
                ) or 0.0

                dept_details[total.name] = (
                    "{0:,.1f}".format(value)
                )
            dept_details['Absent Deduction'] = "{0:,.1f}".format(absent_deduction_dept_total)
            dept_details['departwise'] = True

            payslips.append(dept_details)

        # Grand Total
        dept_grand_total = {}

        dept_grand_total['Employee Code'] = ' Grand Total'

        for column in ATTENDANCE_COLUMNS:
            dept_grand_total[column] = attendance_grand_total[column]

        for total in rule_ids:
            value = sum(
                self.env['hr.payslip.line'].search([
                    ('salary_rule_id', '=', total.id),
                    ('slip_id', 'in', pay_slips.ids)
                ]).mapped('total')
            ) or 0.0

            dept_grand_total[total.name] = (
                "{0:,.1f}".format(value)
            )
        dept_grand_total['Absent Deduction'] = "{0:,.1f}".format(absent_deduction_grand_total)
        return {
            'docs': payslips,
            'payslips': payslips,
            'code_names': code_names,
            'employees': employees,
            'department_wise': department_wise,
            'pay_slips': pay_slips,
            'dept_grand_total': dept_grand_total,
            'from_date': date_from,
            'to_date': date_to,
        }
