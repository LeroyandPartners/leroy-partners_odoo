import base64
import logging

from markupsafe import Markup
from ..models.exceptions import LeroyPartnersApiException

from odoo import api, fields, models, _
from odoo.tools.misc import groupby

_logger = logging.getLogger(__name__)


class ResPartner(models.Model):
    _name = "res.partner"
    _inherit = ["res.partner", "api.leroy.partners.mixin"]

    date_of_birth = fields.Date(string="Date of Birth", copy=False)
    national_register_number = fields.Char(
        string="National Register Number", copy=False
    )

    def execute_followup(self, options):
        """
        Overrides standard follow-up execution to collect and send Leroy invoice data.

        Args:
            options (dict): Follow-up options passed by the calling context.
        Returns:
            dict: Result of the follow-up execution.
        """
        self = self.with_context(invoices_data={})
        res = super(ResPartner, self).execute_followup(options)
        invoices_data = self.env.context.get("invoices_data", False)
        if invoices_data:
            self.send_invoices_to_leroy_partners(list(invoices_data.values()))
        return res

    def _cron_execute_followup_company(self):
        """
        Overridden method
        Executes the follow-up process via scheduled action and sends Leroy invoice data.

        Returns:
            dict: Result of the scheduled follow-up execution.
        """
        self = self.with_context(invoices_data={})
        res = super(ResPartner, self)._cron_execute_followup_company()
        invoices_data = self.env.context.get("invoices_data", False)
        if invoices_data:
            self.send_invoices_to_leroy_partners(list(invoices_data.values()))
        return res

    def _execute_followup_partner(self, options=None):
        """
        Overridden method
        Executes the partner follow-up logic, with custom handling for Leroy & Partners.

        If the partner is associated with the Leroy-specific follow-up level and not excluded from the process,
        performs the standard follow-up logic and prepares invoice data to be sent to Leroy & Partners.

        Args:
            options (dict, optional): Options passed to the follow-up logic.

        Returns:
            dict: Result of the standard follow-up execution.
        """
        self.ensure_one()
        company = self.env.company
        # keep track of the last reminder date sent to the debtors for each aml before updating the followup line
        # of each aml in the "super()" call of the standard method.
        for aml in self.unreconciled_aml_ids:
            aml.last_followup_line_write_date = aml.followup_line_id.write_date

        res = super()._execute_followup_partner(options=options)

        invoices_to_send = self.unreconciled_aml_ids.filtered(
            lambda aml: aml.followup_line_id == company.leroy_followup_line_id
        ).move_id.filtered(
            lambda move: not move.is_sent_to_leroy_partners
            and move.is_inbound(include_receipts=True)
        )
        partner_excluded = self in company.leroy_excluded_partner_ids
        if (
            self.followup_line_id != company.leroy_followup_line_id
            or partner_excluded
            or "invoices_data" not in self.env.context
        ):
            if partner_excluded and invoices_to_send:
                body = _(
                    "This partner is excluded from the debt collection processes, so nothing was sent to "
                    "Leroy & Partners."
                )
                self.sudo().message_post(
                    body=Markup(f'<span class="fw-bolder">{body}</span>')
                )
            # If the partner is not linked to a Leroy follow-up level or is excluded, return the standard result.
            return res

        # Leroy & Partners specific logic #

        if invoices_to_send:
            for company_id, grouped_invoices_list in groupby(
                invoices_to_send, key=lambda inv: inv.company_id.id
            ):
                grouped_invoices = self.env["account.move"].concat(
                    *grouped_invoices_list
                )
                customer_id = self.get_customer_id(
                    self.env["res.company"].browse(company_id)
                )
                files = self.prepare_files(grouped_invoices)
                if customer_id in self.env.context.get("invoices_data"):
                    self.env.context.get("invoices_data")[customer_id]["files"].append(
                        files
                    )
                else:
                    self.env.context.get("invoices_data")[
                        customer_id
                    ] = self.prepare_invoices_data(
                        self.get_lp_formatted_lang(self.get_error_lang()),
                        customer_id,
                        files,
                    )
        return res

    def get_customer_id(self, company):
        """
        Returns the Leroy customer identifier based on commercial partner type (B2B or B2C).

        Args:
            company (res.company): Company to get B2B/B2C identifiers from.
        Returns:
            str: The appropriate customer identifier.
        """
        self.ensure_one()
        return (
            company.leroy_b2b_identifier
            if self.commercial_partner_id.company_type == "company"
            else company.leroy_b2c_identifier
        )

    @api.model
    def get_error_lang(self):
        """
        Return the language to use for error messages sent from Leroy & Partners.

        If the current user is the superuser (OdooBot) and a default language is configured,
        that language is returned. Otherwise, the current user's language is used.
        """
        leroy_default_error_lang = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("leroy_partners_debt_collection.leroy_default_error_lang_id")
        )
        return (
            self.env["res.lang"].browse(int(leroy_default_error_lang)).code
            if self.env.user == self.env.ref("base.user_root")
            and leroy_default_error_lang
            else self.env.user.lang
        )

    @api.model
    def prepare_invoices_data(self, lang, customer_id, files):
        """
        Prepare the invoice data payload for sending to Leroy & Partners.

        :param lang: Language code to use for error messages (e.g., 'EN', 'FR', 'NL', 'DE')
        :param customer_id: Identifier of the customer in Leroy's system
        :param files: List of file dictionaries to include, representing invoices and documents.
        :return: Dictionary formatted for the Leroy API
        """
        return {
            "UserLanguage": lang,
            "customerId": customer_id,
            "files": files,
        }

    def prepare_files(self, invoices):
        """
        Builds a list of invoice data dictionaries formatted for Leroy & Partners.
        Includes invoice info, payment history, debtor details, and encoded PDF document.

        Args:
            invoices (recordset): A set of account.move records to be exported.
        Returns:
            list[dict]: List of formatted invoice data dictionaries.
        """

        def get_first_reminder_date(invoice):
            """
            Get the oldest write date of the followup lines related to the invoice.
            """
            dates = [
                line.last_followup_line_write_date
                for line in self.unreconciled_aml_ids
                if line.move_id.id == invoice.id and line.last_followup_line_write_date
            ]
            if not dates:
                return None
            oldest_date = min(dates)
            return oldest_date.strftime("%Y-%m-%dT%H:%M:%S")

        self.ensure_one()
        moves_st_lines = invoices.get_all_reconciled_statement_lines()
        return [
            {
                "totalAmount": invoice.amount_total,
                "remainingAmount": invoice.amount_residual,
                "invoiceReference": invoice.name or "",
                "invoiceDate": invoice.invoice_date.strftime("%Y-%m-%dT%H:%M:%S")
                if invoice.invoice_date
                else "0001-01-01T00:00:00",
                "firstReminderDate": get_first_reminder_date(invoice)
                or "0001-01-01T00:00:00",
                "invoiceDueDate": invoice.invoice_date_due.strftime("%Y-%m-%dT%H:%M:%S")
                if invoice.invoice_date_due
                else "0001-01-01T00:00:00",
                "debtor": {
                    "debtorType": self.company_type,
                    "debtorLanguage": self.get_lp_formatted_lang(self.lang),
                    "address": {
                        "street": self.street or "",
                        "city": self.city or "",
                        "postalCode": self.zip or "",
                        "country": self.country_id.name or "",
                    },
                    "email": self.email or "",
                    "phone": self.phone or "",
                    "mobile": self.mobile or "",
                    "vatNumber": self.vat
                    if self.vat and self.company_type == "company"
                    else "",
                    "name": self.name,
                    "birthDate": self.date_of_birth.strftime("%Y-%m-%dT%H:%M:%S")
                    if self.date_of_birth and self.company_type == "person"
                    else None,
                    "nationalRegistryNumber": self.national_register_number
                    if self.company_type == "person"
                    else "",
                    "enterpriseNumber": self.company_registry or "",
                },
                "payments": [
                    {
                        "date": st_line.date.strftime("%Y-%m-%dT%H:%M:%S")
                        if st_line.date
                        else "0001-01-01T00:00:00",
                        "communication": st_line.payment_ref or "",
                        "amount": st_line.amount,
                    }
                    for st_line in moves_st_lines.get(invoice, [])
                ],
                "documents": [
                    {
                        "name": invoice.name,
                        "mimeType": "application/pdf",
                        "content": base64.b64encode(
                            self.env["ir.actions.report"]
                            .with_context(force_report_rendering=True)
                            ._render_qweb_pdf(
                                "account.account_invoices", res_ids=invoice.id
                            )[0]
                        ).decode("utf-8"),
                    },
                ],
            }
            for invoice in invoices
        ]

    @api.model
    def send_invoices_to_leroy_partners(self, invoices_data):
        """
        Sends prepared invoice data to Leroy & Partners and handles success or failure.

        Args:
            invoices_data (list[dict]): List of formatted invoice data.
        Returns:
            bool: True if processing completed without error.
        """
        self = self.with_context(lang=self.get_error_lang())
        for data in invoices_data:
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
                res_content = self.create_folder(data)
                if res_content:
                    for success, res_invoices_data in groupby(
                        res_content.get("fileResults", []),
                        key=lambda res_inv: res_inv["success"],
                    ):
                        if success:
                            self.mark_invoices_as_sent_to_leroy_partners(
                                res_invoices_data
                            )
                        else:
                            self.post_error_in_invoice_chatter(res_invoices_data)
            except LeroyPartnersApiException as e:
                self.handle_leroy_partners_api_exception(data, e.args[0])
        return True

    @api.model
    def mark_invoices_as_sent_to_leroy_partners(self, invoices_data):
        """
        Marks invoices as successfully sent and posts confirmation messages in chatter.

        Args:
            invoices_data (list[dict]): Invoice data with invoiceReference and success status.
        """
        for invoice_data in invoices_data:
            invoice = self.get_invoice_based_on_invoice_ref(
                invoice_data.get("invoiceReference")
            )
            if invoice:
                invoice.is_sent_to_leroy_partners = True
                invoice.date_sent_to_leroy_partners = fields.Datetime.now()
                invoice.has_leroy_api_error = False
                move_st_lines = invoice.get_all_reconciled_statement_lines()
                # Mark statement lines already matched as sent to Leroy Partners so they can not be sent again to
                # Leroy Partners.
                if move_st_lines:
                    st_lines = self.env["account.bank.statement.line"].concat(
                        *list(move_st_lines.values())
                    )
                    st_lines.is_sent_to_leroy_partners = True
                message = Markup(
                    '<span class="fw-bolder text-success">'
                    + _(
                        "The invoice data have been successfully sent to Leroy & Partners."
                    )
                    + "</span>"
                )
                invoice.sudo().message_post(body=message)
                invoice.commercial_partner_id.sudo().message_post(
                    body=Markup(
                        f'<a href=# class="fw-bolder" data-oe-model={invoice._name} '
                        f"data-oe-id={invoice.id}>{invoice.name}</a>"
                    )
                    + " : "
                    + message
                )

    @api.model
    def post_error_in_invoice_chatter(self, invoices_data):
        """
        Posts API error messages in the invoice and partner chatters.

        Args:
            invoices_data (list[dict]): Invoice data including error messages.
        """
        for invoice_data in invoices_data:
            invoice = self.get_invoice_based_on_invoice_ref(
                invoice_data.get("invoiceReference")
            )
            if invoice:
                invoice.has_leroy_api_error = True
                message_error = self.get_message_post_error_api_leroy(
                    invoice_data.get("errors")
                )
                message_resolve = self.get_message_post_resolve_api_leroy()
                invoice.sudo().message_post(
                    body=message_error + Markup("<br/>") + message_resolve
                )
                invoice.commercial_partner_id.sudo().message_post(
                    body=Markup(
                        f'<a href=# class="fw-bolder" data-oe-model={invoice._name} '
                        f"data-oe-id={invoice.id}>{invoice.name}</a>"
                    )
                    + " : "
                    + message_error
                )
            _logger.error(
                invoice_data.get("invoiceReference")
                + " : "
                + _(
                    "Could not send invoice data to Leroy & Partners for the following reasons : %s",
                    "\n".join(invoice_data.get("errors")),
                )
            )

    @api.model
    def handle_leroy_partners_api_exception(self, data, error):
        """
        Handles API exceptions by marking invoices with errors and logging messages.

        Args:
            data (dict): Data payload that failed during API submission.
            error (str): Error message or exception string from the API.
        Returns:
            bool: Always returns True after error handling.
        """
        invoices_in_error = self.env["account.move"].search(
            [
                (
                    "name",
                    "in",
                    list(
                        map(
                            lambda file: file["invoiceReference"],
                            data.get("files"),
                        )
                    ),
                ),
                ("company_id", "child_of", self.env.company.id),
            ]
        )
        invoices_in_error.has_leroy_api_error = True
        for invoice_in_error in invoices_in_error:
            message_error = (
                self.get_message_post_error_api_leroy([error])
                + Markup("<br/>")
                + _("Please contact your system administrator for more details.")
            )
            message_resolve = self.get_message_post_resolve_api_leroy()
            invoice_in_error.sudo().message_post(
                body=message_error + Markup("<br/>") + message_resolve
            )
            invoice_in_error.commercial_partner_id.sudo().message_post(
                body=Markup(
                    f'<a href=# class="fw-bolder" data-oe-model={invoice_in_error._name} '
                    f"data-oe-id={invoice_in_error.id}>{invoice_in_error.name}</a>"
                )
                + " : "
                + message_error
            )
            _logger.error(
                invoice_in_error.name
                + " : "
                + _(
                    "Could not send invoice data to Leroy & Partners for the following reason : %s",
                    error,
                )
            )
        return True

    @api.model
    def get_lp_formatted_lang(self, lang_code):
        """
        Maps Odoo language codes to Leroy-compatible language codes (FR, NL, DE, EN).

        Args:
            lang_code (str): Odoo language code (e.g., 'fr_FR', 'nl_BE').
        Returns:
            str: Leroy-compatible language code.
        """
        match lang_code:
            case lang if lang.startswith("fr_"):
                return "FR"
            case lang if lang.startswith("nl_"):
                return "NL"
            case lang if lang.startswith("de_"):
                return "DE"
            case _:
                return "EN"

    @api.model
    def get_invoice_based_on_invoice_ref(self, invoice_ref):
        """
        Retrieves an invoice based on its reference.

        Args:
            invoice_ref (str): The reference name of the invoice.
        Returns:
            recordset: The matched account.move record, or an empty recordset.
        """
        return self.env["account.move"].search(
            [
                ("name", "=", invoice_ref),
                ("company_id", "child_of", self.env.company.id),
            ],
            limit=1,
        )

    @api.model
    def get_message_post_error_api_leroy(self, errors):
        """
        Builds a formatted HTML message for API error display in the chatter.

        Args:
            errors (str): Error messages received from the API.
        Returns:
            Markup: HTML-safe error message to display in chatter.
        """
        if len(errors) > 1:
            count = 1
            str_errors = ""
            for i, error in enumerate(errors):
                str_errors += Markup(
                    f'<span class="fw-bolder">{count} : {error}</span>'
                )
                if i != len(errors) - 1:
                    str_errors += Markup("<br/>")
                count += 1
        elif len(errors) == 1:
            str_errors = Markup(f'<span class="fw-bolder">{errors[0]}</span>')
        else:
            str_errors = Markup(
                '<span class="fw-bolder">' + _("Unknown error.") + "</span>"
            )
        return (
            Markup(
                '<span class="fw-bolder text-danger">'
                + _("An error occurred")
                + "</span>"
            )
            + _(" while sending the data of the invoice to Leroy & Partners :")
            + Markup("<br/>")
            + str_errors
        )

    @api.model
    def get_message_post_resolve_api_leroy(self):
        """
        Returns a help message prompting the user to retry sending after resolution.

        Returns:
            Markup: HTML-safe retry instructions for the chatter.
        """
        return _(
            "After resolving the issue, you can resend the invoice data to Leroy & Partners via the button "
        ) + Markup(
            '<span class="fw-bolder">' + _('"Resend to Leroy & Partners".') + "</span>"
        )
