# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta
from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class HrLoanManualPaymentWizard(models.TransientModel):
    _name = 'hr.loan.manual.payment.wizard'
    _description = 'Loan Manual Payment Wizard'

    # Loan on which the manual payment is being made
    loan_id = fields.Many2one('hr.loan', string="Loan", required=True, readonly=True)
    # Journal used for the payment entry (cash / bank only)
    journal_id = fields.Many2one(
        'account.journal', string="Journal", required=True,
        domain="[('type', 'in', ['cash', 'bank'])]")
    # Payment date, defaults to today
    date = fields.Date(string="Date", required=True, default=fields.Date.context_today)
    # Amount the employee is paying now
    amount = fields.Float(string="Amount", required=True)

    def action_confirm(self):
        self.ensure_one()
        loan = self.loan_id

        # ---- Part A: validations ----
        if self.amount <= 0:
            raise ValidationError(_("Amount must be greater than zero."))
        if self.amount > loan.balance_amount:
            raise ValidationError(_("Amount cannot be greater than the loan balance."))

        # ---- Part B: installment update (same logic as your code) ----
        # First unpaid installment (oldest date)
        installment = loan.loan_lines.filtered(lambda l: not l.paid).sorted('date')[:1]
        if not installment:
            raise UserError(_("There is no unpaid installment available."))

        installment.write({'paid': True, 'paid_amount': self.amount})

        # Difference between installment amount and what was actually paid
        remaining_amount = installment.amount - self.amount

        # Unpaid installments that come after the current one
        next_installments = loan.loan_lines.filtered(
            lambda l: not l.paid and l.date > installment.date
        ).sorted('date')

        if not loan.currency_id.is_zero(remaining_amount):
            if not next_installments:
                # Only create a new installment when something is still unpaid
                if remaining_amount > 0:
                    last_installment = loan.loan_lines.sorted('date')[-1]
                    self.env['hr.loan.line'].create({
                        'date': last_installment.date + relativedelta(months=1),
                        'employee_id': loan.employee_id.id,
                        'loan_id': loan.id,
                        'amount': remaining_amount,
                        'paid': False,
                    })
            else:
                # Spread the difference equally over the next installments
                amount_per_installment = remaining_amount / len(next_installments)
                for next_line in next_installments:
                    next_line.amount += amount_per_installment

        # ---- Part C: journal entry (remove if not needed) ----
        self._create_payment_entry(installment)

        # Refresh total / paid / balance amounts on the loan
        loan._compute_total_amount()
        return {'type': 'ir.actions.act_window_close'}

    def _create_payment_entry(self, installment):
        self.ensure_one()
        loan = self.loan_id
        loan_account = loan.company_id.deduction_against_loan_account_id
        cash_account = self.journal_id.default_account_id
        if not loan_account:
            raise UserError(_("Please configure Deduction Against Loan Account in Company."))
        if not cash_account:
            raise UserError(_("Please configure Default Account in the selected Journal."))

        partner = loan.employee_id.work_contact_id
        label = _("%s - Manual Payment") % loan.name
        move = self.env['account.move'].create({
            'move_type': 'entry',
            'date': self.date,
            'journal_id': self.journal_id.id,
            'company_id': loan.company_id.id,
            'ref': label,
            'loan_id': loan.id,
            'line_ids': [
                # Money comes in: debit cash/bank account
                (0, 0, {
                    'name': label,
                    'account_id': cash_account.id,
                    'partner_id': partner.id if partner else False,
                    'debit': self.amount,
                    'credit': 0.0,
                }),
                # Loan receivable decreases: credit loan account
                (0, 0, {
                    'name': label,
                    'account_id': loan_account.id,
                    'partner_id': partner.id if partner else False,
                    'debit': 0.0,
                    'credit': self.amount,
                }),
            ],
        })
        move.action_post()