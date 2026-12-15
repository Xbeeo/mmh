from odoo import Command


def post_init_hook(env):
    Shift = env['hr.shift']
    defaults = [
        ('Morning Shift', 6.0, 14.0),
        ('Afternoon Shift', 14.0, 22.0),
        ('Night Shift', 22.0, 6.0),
    ]
    for name, hour_from, hour_to in defaults:
        if Shift.search_count([('name', '=', name)]):
            continue
        Shift.create({
            'name': name,
            'line_ids': [Command.create({
                'dayofweek': str(day),
                'hour_from': hour_from,
                'hour_to': hour_to,
            }) for day in range(7)],
        })

    env['hr.attendance'].search([]).modified(['check_in'])
    env.flush_all()
