from odoo import fields, models


class AccountBankStatementLine(models.Model):
    _inherit = "account.bank.statement.line"

    count_retry_send_to_leroy_partners = fields.Integer(
        string="Number of Retry to Send to Leroy & Partners",
        help="Technical field used to store the number of attempts made to send the bank statement infos to Leroy "
        "& Partners. The goal is to stop trying to send it after a certain number of tries.",
        copy=False,
    )
