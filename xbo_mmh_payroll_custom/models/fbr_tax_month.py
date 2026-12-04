from odoo import fields, models


class FbrTaxMonth(models.Model):
    _name = 'fbr.tax.month'          # Technical name of the model; the DB table is created from it
    _description = 'FBR Tax Month'   # Human-readable description, shown in logs and errors
    _order = 'number'                # Always list months in order from 1 to 12

    name = fields.Char(required=True)       # Month name (January...), this is what the user sees
    number = fields.Integer(required=True)  # Month number (1-12), used to match with payslip dates