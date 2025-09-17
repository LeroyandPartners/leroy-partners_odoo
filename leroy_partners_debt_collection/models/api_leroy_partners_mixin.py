import requests
import json
import base64

from ..models.exceptions import LeroyPartnersApiException

from odoo import api, models, _


class ApiLeroyPartnersMixin(models.AbstractModel):
    _name = "api.leroy.partners.mixin"
    _description = """
    API Leroy Partners Mixin. Contains all the methods used to communicate with the Leroy Partners API through
    http requests.
    """

    @api.model
    def _prepare_headers(self):
        """
        Prepare HTTP headers with basic authentication for API requests.

        Returns:
            dict: A dictionary containing 'Content-Type' and 'Authorization' headers.
        """
        username = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("leroy_partners_debt_collection.leroy_api_username")
        )
        password = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("leroy_partners_debt_collection.leroy_api_password")
        )
        credentials = f"{username}:{password}" if username and password else None
        if not credentials:
            return {}
        credentials_bytes = credentials.encode("utf-8")
        base64_bytes = base64.b64encode(credentials_bytes)
        base64_credentials = base64_bytes.decode("utf-8")
        return {
            "Content-Type": "application/json",
            "Authorization": f"Basic {base64_credentials}",
        }

    @api.model
    def _prepare_base_request_parameters(self):
        """
        Prepare the base request parameters for API requests.

        Raises:
            LeroyPartnersApiException: If the endpoint url or the credentials are not configured properly.
        Returns:
            dict: A dictionary containing the endpoint url and headers for the request.
        """
        endpoint_url = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("leroy_partners_debt_collection.leroy_api_endpoint_url")
        )
        headers = self._prepare_headers()
        if not endpoint_url or not headers:
            raise LeroyPartnersApiException(
                _(
                    "Leroy Partners API endpoint url or credentials are not configured properly."
                )
            )
        return {
            "endpoint_url": endpoint_url,
            "headers": headers,
        }

    @api.model
    def create_folder(self, data):
        """
        POST request to the URL "/api/CreateDossier".
        Create a folder in the Leroy Partners database with the invoicing data related to the debt collection.
        Return the content response if the request is successful (HTTP 200) or if there is an error (HTTP 400) to be
        handled. Otherwise, return False.
        """
        params = self._prepare_base_request_parameters()
        data = json.dumps(data)
        url = params["endpoint_url"] + "/api/CreateDossier"
        response = requests.post(url=url, data=data, headers=params["headers"])
        handled_response = self.handle_api_response(response)
        if handled_response and handled_response["status"] in (200, 400):
            return handled_response["content"]
        return False

    @api.model
    def check_customer(self, identifier):
        """
        GET request to the URL "/api/CheckCustomer".
        Check if a customer exists in the Leroy Partners database, based on an identifier (leroy_b2b_identifier
        or leroy_b2c_identifier).
        """
        params = self._prepare_base_request_parameters()
        url = params["endpoint_url"] + "/api/CheckCustomer"
        response = requests.get(
            url=url, params="customerId=" + identifier, headers=params["headers"]
        )
        if response.status_code == 200:
            return True
        return False

    @api.model
    def post_accr(self, data):
        """
        POST request to the URL "/api/PostACCR".
        Send payments data to the Leroy Partners database.
        """
        params = self._prepare_base_request_parameters()
        data = json.dumps(data)
        url = params["endpoint_url"] + "/api/PostACCR"
        response = requests.post(url=url, data=data, headers=params["headers"])
        handled_response = self.handle_api_response(response)
        if handled_response and handled_response["status"] in (200, 400):
            return handled_response["content"]
        return False

    @api.model
    def handle_api_response(self, response):
        """
        Handles an API response based on HTTP status code and content.

        Raises:
            LeroyPartnersApiException: If an error is detected in the HTTP response.

        Returns:
            dict | None: A dictionary with 'status' and 'content' keys for handled responses,
            or None for HTTP 204 (No Content).
        """
        content = json.loads(response.content) if response.content else {}
        status = response.status_code

        # Cases that need to be handled
        if status in (200, 201, 400):
            # Success with content (GET or POST) or error to be handled (e.g., 400)
            return {"status": status, "content": content}

        # Success with no content (e.g., DELETE)
        elif status == 204:
            return None

        # Error cases
        else:
            error_message = (
                f"({content.get('status')}) {content.get('title')} : {content.get('detail')}"
                if content
                else f"({status}) {response.reason}"
            )
            raise LeroyPartnersApiException(error_message)
