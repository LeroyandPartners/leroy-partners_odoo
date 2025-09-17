from odoo import fields, models, _
from odoo.exceptions import UserError


class ResConfigSettings(models.TransientModel):
    _name = "res.config.settings"
    _inherit = ["res.config.settings", "api.leroy.partners.mixin"]

    leroy_api_endpoint_url = fields.Char(
        string="Leroy & Partners API Endpoint URL",
        help="Base URL of the Leroy & Partners API used for debt collection communication.",
        config_parameter="leroy_partners_debt_collection.leroy_api_endpoint_url",
    )
    leroy_api_username = fields.Char(
        string="Leroy & Partners API Username",
        help="Username used to authenticate with the Leroy & Partners API.",
        config_parameter="leroy_partners_debt_collection.leroy_api_username",
    )
    leroy_api_password = fields.Char(
        string="Leroy & Partners API Password",
        help="Password used to authenticate with the Leroy & Partners API.",
        config_parameter="leroy_partners_debt_collection.leroy_api_password",
    )
    leroy_b2b_identifier = fields.Char(
        related="company_id.leroy_b2b_identifier",
        string="Leroy & Partners B2B Identifier",
        help="Unique identifier used by Leroy & Partners to track B2B debtors.",
        readonly=False,
    )
    leroy_b2c_identifier = fields.Char(
        related="company_id.leroy_b2c_identifier",
        string="Leroy & Partners B2C Identifier",
        help="Unique identifier used by Leroy & Partners to track B2C debtors.",
        readonly=False,
    )
    leroy_followup_line_id = fields.Many2one(
        comodel_name="account_followup.followup.line",
        related="company_id.leroy_followup_line_id",
        string="Follow-up Level",
        help="The follow-up level that triggers the sending of debt collection data to Leroy & Partners. "
        "By default, this is set to the 'Leroy & Partners' follow-up level (which must have the field "
        "'Is Leroy & Partners' checked).",
        domain="[('is_leroy_partners', '=', True)]",
        readonly=False,
    )
    leroy_excluded_partner_ids = fields.Many2many(
        comodel_name="res.partner",
        related="company_id.leroy_excluded_partner_ids",
        string="Excluded Partners",
        help="Partners to exclude from Leroy & Partners debt collection processes.",
        readonly=False,
    )
    leroy_bank_account_number = fields.Char(
        string="Leroy & Partners Bank Account Number",
        help="Bank account number used for Leroy & Partners transactions.",
        config_parameter="leroy_partners_debt_collection.leroy_bank_account_number",
    )
    leroy_default_error_lang_id = fields.Many2one(
        comodel_name="res.lang",
        string="Default Language for Leroy & Partners Error Messages",
        config_parameter="leroy_partners_debt_collection.leroy_default_error_lang_id",
        help="Language into which error messages returned by Leroy & Partners will be translated, by default. This is "
        "especially useful for error messages that can not be translated into the user's language "
        "(e.g. when a scheduled task is triggered).",
    )

    def test_connection_leroy_b2b_identifier(self):
        """
        Test whether the Leroy & Partners B2B identifier is valid in the Leroy & Partners production database.

        Returns:
            dict: A client action with a success or failure notification.
        """
        return self._test_connection_leroy_identifier(
            self.env.company.leroy_b2b_identifier, "B2B"
        )

    def test_connection_leroy_b2c_identifier(self):
        """
        Test whether the Leroy & Partners B2C identifier is valid in the Leroy & Partners production database.

        Returns:
            dict: A client action with a success or failure notification.
        """
        return self._test_connection_leroy_identifier(
            self.env.company.leroy_b2c_identifier, "B2C"
        )

    def _test_connection_leroy_identifier(self, identifier, type):
        """
        Validate the given Leroy & Partners identifier and display the result.

        Args:
            identifier (str): The identifier to validate (B2B or B2C).
            type (str): A label indicating the type of identifier ("B2B" or "B2C").
        Raises:
            UserError: If no identifier is provided.
        Returns:
            dict: A client action with a success or failure notification.
        """
        if not identifier:
            raise UserError(
                _(
                    "Please set the Leroy & Partners %s Identifier in order to test its validity.",
                    type,
                )
            )
        success = self.check_customer(identifier)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success" if success else "danger",
                "title": _("Success !") if success else _("Failure !"),
                "message": _("The %s Identifier is valid.", type)
                if success
                else _("The %s Identifier is not valid.", type),
                "sticky": False,
            },
        }
