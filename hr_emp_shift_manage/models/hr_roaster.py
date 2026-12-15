from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class HrRoaster(models.Model):
    _name = 'hr.roaster'                                         # Technical name of the new model
    _description = 'Roaster'
    _inherit = ['mail.thread', 'mail.activity.mixin']            # Adds chatter and field tracking support
    _order = 'date desc, id desc'                                # Newest roaster first in list view

    date = fields.Date(                                          # Date of the roaster
        required=True, default=fields.Date.context_today, tracking=True)
    requester_id = fields.Many2one(                              # Employee who requests the change
        'hr.employee', string='Requester', required=True, tracking=True)
    shift_id = fields.Many2one(                                  # Current shift of the requester (snapshot)
        'hr.shift', string='Shift',
        compute='_compute_requester_shift',
        store=True, readonly=True, tracking=True)                # store=True is needed so tracking works
    substitute_id = fields.Many2one(                             # Employee who will take the requester's place
        'hr.employee', string='Substitute', required=True, tracking=True)
    substitute_shift_id = fields.Many2one(                       # Current shift of the substitute (snapshot)
        'hr.shift', string='Substitute Shift',
        compute='_compute_substitute_shift',
        store=True, readonly=True, tracking=True)
    reason = fields.Char(tracking=True)                          # Why the change is needed
    state = fields.Selection([                                   # Workflow status
        ('draft', 'Draft'),
        ('confirm', 'Confirmed'),
        ('cancel', 'Cancelled'),
    ], default='draft', required=True, tracking=True, copy=False)

    # Depends ONLY on requester_id (not requester_id.shift_id), so old records keep the shift they had
    # at that time, even if the employee's current shift changes later.
    @api.depends('requester_id')
    def _compute_requester_shift(self):
        for rec in self:
            rec.shift_id = rec.requester_id.shift_id             # Copy the employee's current shift (field on hr.employee)

    @api.depends('substitute_id')
    def _compute_substitute_shift(self):
        for rec in self:
            rec.substitute_shift_id = rec.substitute_id.shift_id # Same logic for the substitute

    @api.depends('requester_id', 'date')
    def _compute_display_name(self):
        for rec in self:                                         # Record title, e.g. "John - 2026-11-25"
            rec.display_name = '%s - %s' % (rec.requester_id.name or '', rec.date or '')

    @api.constrains('requester_id', 'date', 'state')
    def _check_unique_confirmed(self):
        for rec in self:
            if rec.state != 'confirm':                           # Only confirmed records are checked
                continue
            duplicate = self.search_count([                      # Any OTHER confirmed record, same requester and date?
                ('id', '!=', rec.id),
                ('state', '=', 'confirm'),
                ('requester_id', '=', rec.requester_id.id),
                ('date', '=', rec.date),
            ])
            if duplicate:
                raise ValidationError(_(
                    "A confirmed roaster already exists for %(employee)s on %(date)s.",
                    employee=rec.requester_id.name, date=rec.date))

    def action_confirm(self):
        self.write({'state': 'confirm'})                         # Constraint above runs automatically on write

    def action_cancel(self):
        self.write({'state': 'cancel'})

    def action_reset_draft(self):
        self.write({'state': 'draft'})
