# -*- coding: utf-8 -*-
{
    "name": "Xbo MMH Payroll Report",

    'version': '19.0.0.0',

    'summary': """Xbo MMH Payroll Report""",


    'description': """Xbo MMH Payroll Report""",

    'category': 'Payroll',

    'author': "Xbeeo",

    'website': 'https://xbeeo.com/',

    "depends": ['base','xbo_mmh_payroll_custom'],

    "data": [
        'security/ir.model.access.csv',
        'report/payslip_template.xml',
        'report/employee_pf_template.xml',
        'report/custom_report_payslip_template.xml',
        'report/fnf_settlement_report.xml',
        'report/report_action.xml',
        'wizards/employee_payslip_wizard.xml',
        'wizards/employee_pf_report_wizard.xml',
        'wizards/loan_balance_report_wizard_views.xml',
        'wizards/fbr_tax_report_wizard_views.xml',
        'wizards/payroll_analysis_wizard_views.xml',
        'wizards/fnf_settlement_wizard_views.xml',
    ],




    'license': 'LGPL-3',
    'installable': True,
    'auto_install': False,



}
