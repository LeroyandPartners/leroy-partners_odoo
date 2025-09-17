from odoo import fields, models


class AccountFollowupFollowupLine(models.Model):
    _inherit = "account_followup.followup.line"

    is_leroy_partners = fields.Boolean(
        string="Is Leroy & Partners",
        help="Indicates whether this follow-up line is specifically for Leroy & Partners debt collection.",
        copy=False,
    )
