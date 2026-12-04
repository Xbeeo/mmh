import re   # To turn the deduction name into a clean rule code

from odoo import api, fields, models


class HrDeduction(models.Model):
    _name = 'hr.deduction'            # Config model: one record per deduction type
    _description = 'Payroll Deduction'

    name = fields.Char(required=True)                      # Deduction name, also becomes the salary rule name
    code = fields.Char(readonly=True, copy=False)          # Rule code, generated automatically
    rule_id = fields.Many2one('hr.salary.rule', string='Salary Rule', readonly=True, copy=False)   # The rule created for this deduction

    # Same name cannot be created twice (otherwise two rules with the same name would be made)
    _name_unique = models.Constraint('UNIQUE(name)', 'This deduction already exists!')

    @api.model_create_multi
    def create(self, vals_list):
        deductions = super().create(vals_list)   # First create the deduction records normally
        for deduction in deductions:
            deduction._create_salary_rule()      # Then create a salary rule for each one
        return deductions

    def write(self, vals):
        res = super().write(vals)
        if 'name' in vals:
            # Keep the rule name in sync when the deduction is renamed (code stays the same)
            for deduction in self.filtered('rule_id'):
                deduction.rule_id.sudo().write({'name': deduction.name})
        return res

    def _create_salary_rule(self):
        self.ensure_one()
        Rule = self.env['hr.salary.rule'].sudo()   # sudo so any user who can create a deduction can create the rule

        # Code like DED_LOAN_AGAINST_PF made from the name (letters/numbers only, upper case)
        slug = re.sub(r'[^A-Za-z0-9]+', '_', self.name).strip('_').upper() or str(self.id)
        code = 'DED_%s' % slug
        if Rule.search_count([('code', '=', code)]):
            code = '%s_%s' % (code, self.id)       # Code already used by another rule, make it unique with the id

        rule = Rule.create({
            'name': self.name,                                   # Same name as the deduction
            'code': code,
            'category_id': self.env.ref('om_hr_payroll.DED').id, # Deduction category, same as your demo rule
            'amount_select': 'code',                             # Amount is calculated with Python code
            # Negative sum of this deduction's lines on the payslip (the id is fixed inside the code)
            'amount_python_compute': 'result = -(contract.hr_deduction_calculation(payslip, %d))' % self.id,
            'appears_on_payslip': True,                          # Show the line on the payslip
            'sequence': 180,                                     # Before Net, same as your demo rule
        })
        self.write({'code': code, 'rule_id': rule.id})           # Remember the rule on the deduction

        # A rule only computes if it is on the salary structure, so add it to all structures
        structures = self.env['hr.payroll.structure'].sudo().search([])
        structures.write({'rule_ids': [(4, rule.id)]})           # (4, id) = link existing record, keeps other rules


class HrDeductionInput(models.Model):
    _name = 'hr.deduction.input'       # One line of the Deduction list on the payslip
    _description = 'Payslip Deduction Line'

    payslip_id = fields.Many2one('hr.payslip', string='Payslip', required=True, ondelete='cascade')   # Lines are deleted with the payslip
    deduction_id = fields.Many2one('hr.deduction', string='Name', required=True)                      # Which deduction
    description = fields.Char(string='Description')
    amount = fields.Float(string='Amount')