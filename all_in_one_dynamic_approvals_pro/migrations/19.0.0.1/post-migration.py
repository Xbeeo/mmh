# -*- coding: utf-8 -*-
"""Stop approvals from restarting when the state / stage of a record changes.

The stored computed field ``x_approver_ids`` (created on every approved model)
depended on ``state`` / ``stage_id``. Each change of state rebuilt all the
approver lines as "waiting", which restarted an approval that had already
been approved. Only state specific approvals need that dependency.

A plain SQL update is used on purpose: the custom fields are loaded from this
table when the registry is built right after the migration.
"""


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE ir_model_fields f
           SET depends = 'x_approval_id,x_compute'
          FROM ir_model m
         WHERE f.model_id = m.id
           AND f.name = 'x_approver_ids'
           AND f.state = 'manual'
           AND f.depends ~ '(^|,)\\s*(state|stage_id)\\s*(,|$)'
           AND NOT EXISTS (
                 SELECT 1 FROM dynamic_approval a
                  WHERE a.model_id = m.id
                    AND a.state_specific_approval IS TRUE
                    AND a.state != 'cancel')
    """)
