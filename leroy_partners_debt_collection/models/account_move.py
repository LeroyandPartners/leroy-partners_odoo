from markupsafe import Markup

from odoo import fields, models, _
from odoo.exceptions import UserError

MAX_ATTEMPTS_SEND_BANK_STATEMENT_INFOS = 10


class AccountMove(models.Model):
    _inherit = "account.move"

    is_sent_to_leroy_partners = fields.Boolean(
        string="Sent to Leroy & Partners",
        help="Indicates whether the invoice information or statement line information has been successfully sent to "
        "Leroy & Partners for debt collection.",
        copy=False,
    )
    has_leroy_api_error = fields.Boolean(
        string="Leroy API Error Detected",
        help="Indicates that the invoice data failed to be transmitted to the Leroy & Partners API.",
        copy=False,
    )
    date_sent_to_leroy_partners = fields.Datetime(
        string="Date Sent to Leroy & Partners",
        help="The date when the invoice information was sent to Leroy & Partners for debt collection.",
        copy=False,
    )

    def action_resend_to_leroy_partners(self):
        """
        Resend invoice data to Leroy & Partners for invoices with API errors that have not been
        successfully sent yet.
        For each invoice matching the criteria, prepares invoice data and triggers sending.

        Args:
            self (recordset): AccountMove records to process.
        """
        res_partner_model = self.env["res.partner"]
        invalid_moves = self.filtered(
            lambda m: (
                not m.has_leroy_api_error
                or m.is_sent_to_leroy_partners
                or not m.is_inbound(include_receipts=True)
            )
        )
        if invalid_moves:
            raise UserError(
                _(
                    "Some invoices do not meet the required criteria to be resent to Leroy & Partners:\n\n%s"
                    % "\n".join(invalid_moves.mapped("name"))
                )
            )

        for move in self:
            if move.partner_id in move.company_id.leroy_excluded_partner_ids:
                # Skip sending to Leroy & Partners for excluded partners
                body = _(
                    "This partner is excluded from the debt collection processes, so nothing was sent to Leroy & "
                    "Partners."
                )
                move.sudo().message_post(
                    body=Markup(f'<span class="fw-bolder">{body}</span>')
                )
                continue
            partner = move.commercial_partner_id
            customer_id = partner.get_customer_id(move.company_id)
            file = partner.prepare_files(move)
            invoice_data = res_partner_model.prepare_invoices_data(
                res_partner_model.get_lp_formatted_lang(self.env.user.lang),
                customer_id,
                file,
            )
            res_partner_model.send_invoices_to_leroy_partners([invoice_data])

    def get_all_reconciled_statement_lines(self, is_sent=False):
        """
        Collects all reconciled statement lines for the given moves (invoices),
        optionally filtering those that have been sent to Leroy Partners.

        Args:
            is_sent (bool): Flag to filter statement lines that have been sent to Leroy Partners.

        Returns:
            dict: A dictionary mapping each move to its reconciled statement lines.
        """

        def _filter_st_lines(st_lines, move):
            """Centralizes common filtering logic for statement lines."""
            return st_lines.filtered(
                lambda st_line: not st_line.is_sent_to_leroy_partners
                and st_line.date >= move.date_sent_to_leroy_partners.date()
                and st_line.account_number != leroy_bank_account_number
                and st_line.count_retry_send_to_leroy_partners
                <= MAX_ATTEMPTS_SEND_BANK_STATEMENT_INFOS
            )

        leroy_bank_account_number = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("leroy_partners_debt_collection.leroy_bank_account_number")
        )

        moves_st_lines = {}
        # Collect reconciled statement lines for each invoice
        for move in self:
            reconciled_partials = move.sudo()._get_all_reconciled_invoice_partials()
            reconciled_partials_amls = self.env["account.move.line"].concat(
                *list(map(lambda rp: rp["aml"], reconciled_partials))
            )
            st_lines = (
                _filter_st_lines(reconciled_partials_amls.statement_line_id, move)
                if is_sent
                else reconciled_partials_amls.statement_line_id
            )
            if st_lines:
                moves_st_lines[move] = st_lines
            # Collect statement lines from payments related to reconciled partials
            for payment in reconciled_partials_amls.filtered(
                lambda aml: not aml.statement_line_id and aml.payment_id
            ).mapped("payment_id"):
                payment_st_lines = (
                    _filter_st_lines(payment.reconciled_statement_line_ids, move)
                    if is_sent
                    else payment.reconciled_statement_line_ids
                )
                if payment_st_lines:
                    existing_lines = moves_st_lines.get(
                        move, self.env["account.bank.statement.line"]
                    )
                    moves_st_lines[move] = existing_lines | payment_st_lines
        return moves_st_lines
