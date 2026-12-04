
# -*- coding: utf-8 -*-

from odoo import models, fields, api
from dateutil.relativedelta import relativedelta


class FnFSettlementReport(models.AbstractModel):
    _name = 'report.xbo_mmh_payroll_report.fnf_settlement'
    _description = 'FnF Settlement Report'



    @api.model
    def _get_report_values(self, docids, data=None):

        docs = self.env['hr.payslip'].browse(docids)

        fnf_info = {}

        def format_date(value):
            return (
                fields.Date.to_date(value).strftime('%d/%m/%Y')
                if value else ''
            )

        for payslip in docs:

            employee = payslip.employee_id

            contracts = self.env['hr.version'].search([
                ('employee_id', '=', employee.id),
                ('contract_date_start', '!=', False),
            ], order='contract_date_start asc, id asc')

            first_contract = contracts[:1]
            last_contract = contracts[-1:] if contracts else False

            joining_date = (
                first_contract.contract_date_start
                if first_contract else False
            )

            confirmation_date = (
                first_contract.confirmation_date
                if first_contract else False
            )

            leaving_date = (
                last_contract.contract_date_end
                if last_contract else False
            )

            resign_date = (
                last_contract.resignation_date
                if last_contract else False
            )

            # FnF Days
            fnf_days = 0

            if payslip.date_from and payslip.date_to:
                fnf_days = (
                    fields.Date.to_date(payslip.date_to)
                    - fields.Date.to_date(payslip.date_from)
                ).days + 1

            # Total Period of Service
            service_period = ''

            if joining_date and leaving_date:
                joining = fields.Date.to_date(joining_date)
                leaving = fields.Date.to_date(leaving_date)

                if leaving >= joining:
                    difference = relativedelta(leaving, joining)

                    service_period = (
                        f"{difference.years} Year(s), "
                        f"{difference.months} Month(s), "
                        f"{difference.days} Day(s)"
                    )

            fnf_info[payslip.id] = {
                'joining_date': format_date(joining_date),
                'confirmation_date': format_date(confirmation_date),
                'resign_date': format_date(resign_date),
                'leaving_date': format_date(leaving_date),
                'fnf_days': fnf_days,
                'service_period': service_period,
            }

        return {
            'doc_ids': docids,
            'doc_model': 'hr.payslip',
            'docs': docs,
            'fnf_info': fnf_info,
        }
