from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    leroy_b2b_identifier = fields.Char(
        string="Leroy & Partners B2B Identifier",
        help="Unique identifier used by Leroy & Partners to track B2B debtors.",
    )
    leroy_b2c_identifier = fields.Char(
        string="Leroy & Partners B2C Identifier",
        help="Unique identifier used by Leroy & Partners to track B2C debtors.",
    )
    leroy_followup_line_id = fields.Many2one(
        comodel_name="account_followup.followup.line",
        string="Follow-up Level",
        help="The follow-up level that triggers the sending of debt collection data to Leroy & Partners. "
        "By default, this is set to the 'Leroy & Partners' follow-up level (which must have the field "
        "'Is Leroy & Partners' checked).",
        domain="[('is_leroy_partners', '=', True)]",
    )
    leroy_excluded_partner_ids = fields.Many2many(
        comodel_name="res.partner",
        string="Excluded Partners",
        help="Partners to exclude from Leroy & Partners debt collection processes.",
    )
