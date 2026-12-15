# Ye file Odoo ko batati hai ke module ka naam, dependencies aur files kaunsi hain
{
    'name': 'HR Employee Shift Management',
    'version': '19.0.1.0.0',
    'category': 'Human Resources/Attendances',
    'summary': 'Define shifts and auto-detect shift on every attendance',
    'depends': ['hr', 'hr_attendance'],
    'data': [
        'security/ir.model.access.csv',
        'security/security.xml',
        'views/hr_shift_views.xml',
        'views/hr_attendance_views.xml',
        'views/hr_employee_views.xml',
        'views/hr_roaster_views.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
