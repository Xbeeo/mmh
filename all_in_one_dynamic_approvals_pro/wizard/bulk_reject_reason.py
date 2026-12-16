# -*- coding: utf-8 -*-
import logging

from odoo import api, fields, models, _

_logger = logging.getLogger(__name__)


class BulkRejectReason(models.TransientModel):
    """Ask one reject reason and reject all the selected records, the same
    way the Reject button of the form does for a single record."""
    _name = 'bulk.reject.reason'
    _description = 'Bulk Approval Reject Reason'

    res_model = fields.Char(required=True)
    res_ids = fields.Char(required=True)
    reject_reason = fields.Text(
        string='Approval Reject Reason', required=True,
        help="This reason is applied to all the selected records")
    summary = fields.Text(string='Selected Records', compute='_compute_summary')

    def _get_records(self):
        self.ensure_one()
        ids = [int(i) for i in (self.res_ids or '').split(',') if i]
        return self.env[self.res_model].browse(ids).exists()

    @api.depends('res_model', 'res_ids')
    def _compute_summary(self):
        approval = self.env['dynamic.approval']
        for wizard in self:
            if not (wizard.res_model and wizard.res_ids):
                wizard.summary = ''
                continue
            can, cannot = [], []
            for record in wizard._get_records():
                why = approval._bulk_check_record(record)
                if why:
                    cannot.append("%s (%s)" % (record.display_name, why))
                else:
                    can.append(record.display_name)
            lines = [_("Will be rejected: %s", len(can))]
            if cannot:
                lines.append(_("Will be skipped: %s", len(cannot)))
                lines.extend("  - " + c for c in cannot[:10])
                if len(cannot) > 10:
                    lines.append(_("  ... and %s more", len(cannot) - 10))
            wizard.summary = "\n".join(lines)

    def action_reject(self):
        self.ensure_one()
        approval = self.env['dynamic.approval']
        done, skipped, failed = [], [], []
        for record in self._get_records():
            why = approval._bulk_check_record(record)
            if why:
                skipped.append((record, why))
                continue
            try:
                with self.env.cr.savepoint():
                    # reuse the exact code of the single record Reject button
                    self.env['reject.reason'].with_context(
                        origin=str(record)).create(
                        {'reject_reason': self.reject_reason}).reject()
                done.append(record)
            except Exception as error:  # keep going with the other records
                _logger.exception("Bulk reject failed for %s", record)
                failed.append((record, str(error)))
        return approval._bulk_result_action(_("Bulk Reject"), done, skipped,
                                            failed)
