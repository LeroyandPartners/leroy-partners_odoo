import logging

from markupsafe import Markup
from ..models.exceptions import LeroyPartnersApiException

from odoo import api, fields, models, _
from odoo.tools.misc import groupby

_logger = logging.getLogger(__name__)


class AccountMoveLine(models.Model):
    _name = "account.move.line"
    _inherit = ["account.move.line", "api.leroy.partners.mixin"]

    last_followup_line_write_date = fields.Datetime(
        string="Last Follow-up Line Write Date",
        help="The last date when the follow-up line of the move line was written. It is a technical field used "
        "in the Leroy & Partners debt collection process to keep track of the last reminder sent to the debtors.",
        copy=False,
    )

    @api.model
    def _cron_send_bank_statement_infos_to_leroy_partners(self):
        """
        Scheduled task to send bank statement information to Leroy & Partners
        for invoices that have been sent and are partially or fully paid.

        Iterates over companies with Leroy identifiers, collects relevant bank
        statement lines, prepares data, and sends it.
        """
        for company in self.env["res.company"].search(
            [
                "|",
                ("leroy_b2b_identifier", "!=", False),
                ("leroy_b2c_identifier", "!=", False),
            ]
        ):
            self = self.with_company(company)
            invoices_sent_to_leroy = self.env["account.move"].search(
                [
                    ("is_sent_to_leroy_partners", "=", True),
                    ("company_id", "=", company.id),
                    ("move_type", "=", "out_invoice"),
                    ("payment_state", "in", ("in_payment", "paid", "partial")),
                ]
            )
            moves_st_lines = invoices_sent_to_leroy.get_all_reconciled_statement_lines(
                is_sent=True
            )
            for move, st_lines in moves_st_lines.items():
                customer_id = move.partner_id.get_customer_id(company)
                if not customer_id:
                    continue
                data = self._prepare_data(customer_id, move, st_lines)
                self._send_bank_statement_infos_to_leroy_partners(data, st_lines)

    @api.model
    def _prepare_data(self, customer_id, move, st_lines):
        """
        Prepare the data structure to send bank statement info to Leroy & Partners.

        Args:
            customer_id (str): Leroy identifier for the customer.
            move (recordset): The invoice/move record.
            st_lines (recordset): Bank statement lines related to the move.
        Returns:
            dict: Data payload formatted for Leroy & Partners API.
        """
        return {
            "customerId": customer_id,
            "invoiceReference": move.name or "",
            "payments": [
                {
                    "paymentReference": st_line.name or "",
                    "date": st_line.date.strftime("%Y-%m-%dT%H:%M:%S")
                    if st_line.date
                    else "0001-01-01T00:00:00",
                    "communication": st_line.payment_ref or "",
                    "amount": st_line.amount,
                }
                for st_line in st_lines
            ],
        }

    @api.model
    def _send_bank_statement_infos_to_leroy_partners(self, data, st_lines):
        """
        Send bank statement information to Leroy & Partners and handle response.

        Args:
            data (dict): Prepared data payload for sending.
            st_lines (recordset): Bank statement lines being sent.
        Returns:
            bool: True if processing completed (including handling errors).
        """
        try:
            if not data["customerId"]:
                raise LeroyPartnersApiException(
                    _(
                        "You did not fill in the configuration setting 'Leroy & Partners B2B Identifier' if the "
                        "debtor is a company or the configuration setting 'Leroy & Partners B2C Identifier' if the "
                        "debtor is an individual. These informations should have been provided to you by "
                        "Leroy & Partners."
                    )
                )
            res_content = self.post_accr(data)
            invoice = self.env["res.partner"].get_invoice_based_on_invoice_ref(
                data.get("invoiceReference")
            )
            if res_content and invoice:
                for success, payments_data in groupby(
                    res_content.get("payments", []),
                    key=lambda pay: pay["success"],
                ):
                    if success:
                        self.mark_bank_st_line_as_sent_to_leroy_partners(
                            payments_data, invoice
                        )
                    else:
                        self.log_api_leroy_error(payments_data)
            return True
        except LeroyPartnersApiException as e:
            _logger.error(
                " - ".join(st_lines.mapped("name"))
                + " : "
                + _(
                    "Error sending bank statement line infos to Leroy & Partners : %s",
                    e.args[0],
                )
            )
            # Increase the number of attempts to send the bank statement infos to Leroy. When we hit
            # 'MAX_ATTEMPTS_SEND_BANK_STATEMENT_INFOS' number of attempts, we stop trying to send the infos to Leroy
            # in order to avoid infinity sending in case of an unresolved error.
            for st_line in st_lines:
                st_line.count_retry_send_to_leroy_partners += 1
            return True

    @api.model
    def mark_bank_st_line_as_sent_to_leroy_partners(self, payments_data, invoice):
        """
        Mark bank statement lines as sent and post success messages in invoice chatter.

        Args:
            data (dict): Dict of payment results data from Leroy API.
        """
        for data in payments_data:
            st_line = self.get_st_line_based_on_payment_ref(
                data.get("paymentReference")
            )
            if st_line:
                st_line.is_sent_to_leroy_partners = True
                st_line.count_retry_send_to_leroy_partners = 0
            message = Markup(
                '<span class="fw-bolder text-success">'
                + _(
                    "The bank statement line data have been successfully sent to Leroy & Partners."
                )
                + "</span>"
            )
            body = (
                Markup(
                    f'<a href=# class="fw-bolder" data-oe-model={st_line._name} '
                    f"data-oe-id={st_line.id}>{st_line.name}</a>"
                )
                if st_line
                else data.get("paymentReference")
            )
            invoice.sudo().message_post(body=body + " : " + message)

    @api.model
    def log_api_leroy_error(self, payments_data):
        """
        Log API errors related to payment data sent to Leroy & Partners.

        Args:
            payments_data (list of dict): Each dict should contain a 'paymentReference' and a list of 'errors'.
        """
        for data in payments_data:
            payment_ref = data.get("paymentReference")
            _logger.error(
                payment_ref
                + " : "
                + _(
                    "Could not send bank statement line data to Leroy & Partners for the following reasons : %s",
                    "\n".join(data.get("errors")),
                )
            )

    @api.model
    def get_st_line_based_on_payment_ref(self, st_line_ref):
        """
        Retrieve a bank statement line using the given statement line reference.

        Args:
            st_line_ref (str): The reference of the bank statement line.
        Returns:
            recordset: A single account.bank.statement.line record matching the reference, or an empty recordset.
        """
        return self.env["account.bank.statement.line"].search(
            [
                ("name", "=", st_line_ref),
                ("company_id", "child_of", self.env.company.id),
            ],
            limit=1,
        )
