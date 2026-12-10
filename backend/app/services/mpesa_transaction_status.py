from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import settings
from app.services.mpesa_oauth import MpesaOAuthClient, MpesaOAuthError


class MpesaTransactionStatusError(Exception):
    """Base exception for M-Pesa Transaction Status failures."""


class MpesaTransactionStatusConfigurationError(
    MpesaTransactionStatusError
):
    """Raised when Transaction Status configuration is invalid."""


class MpesaTransactionStatusValidationError(
    MpesaTransactionStatusError
):
    """Raised when Transaction Status input is invalid."""


class MpesaTransactionStatusAuthenticationError(
    MpesaTransactionStatusError
):
    """Raised when Daraja rejects Transaction Status authentication."""


class MpesaTransactionStatusProviderError(
    MpesaTransactionStatusError
):
    """Raised when Daraja cannot process a status request."""


@dataclass(frozen=True, slots=True)
class MpesaTransactionStatusRequestResult:
    """Acknowledgement returned when Daraja accepts a status query."""

    conversation_id: str
    originator_conversation_id: str
    response_code: str
    response_description: str

    @property
    def is_accepted(self) -> bool:
        return self.response_code == "0"


class MpesaTransactionStatusClient:
    """Submit independent M-Pesa transaction status queries."""

    QUERY_PATH = "/mpesa/transactionstatus/v1/query"
    COMMAND_ID = "TransactionStatusQuery"
    IDENTIFIER_TYPE_SHORTCODE = 4

    BASE_URLS = {
        "sandbox": "https://sandbox.safaricom.co.ke",
        "production": "https://api.safaricom.co.ke",
    }

    def __init__(
        self,
        *,
        oauth_client: MpesaOAuthClient | None = None,
        enabled: bool | None = None,
        environment: str | None = None,
        shortcode: str | None = None,
        initiator_name: str | None = None,
        security_credential: str | None = None,
        result_url: str | None = None,
        timeout_url: str | None = None,
        timeout: float | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.enabled = (
            settings.mpesa_enabled if enabled is None else enabled
        )
        self.environment = (
            settings.mpesa_environment
            if environment is None
            else environment
        )
        self.shortcode = (
            settings.mpesa_shortcode if shortcode is None else shortcode
        )
        self.initiator_name = (
            settings.mpesa_initiator_name
            if initiator_name is None
            else initiator_name
        )
        self.security_credential = (
            settings.mpesa_security_credential.get_secret_value()
            if security_credential is None
            else security_credential
        )
        self.result_url = (
            settings.mpesa_transaction_status_result_url
            if result_url is None
            else result_url
        )
        self.timeout_url = (
            settings.mpesa_transaction_status_timeout_url
            if timeout_url is None
            else timeout_url
        )
        self.timeout = (
            settings.mpesa_timeout_seconds
            if timeout is None
            else timeout
        )

        self._oauth_client = oauth_client
        self._owns_http_client = http_client is None
        self._http_client = http_client or httpx.Client(
            timeout=self.timeout
        )

        try:
            self._validate_configuration()
        except Exception:
            if self._owns_http_client:
                self._http_client.close()
            raise

    def _validate_configuration(self) -> None:
        if not self.enabled:
            raise MpesaTransactionStatusConfigurationError(
                "M-Pesa integration is disabled."
            )

        if self.environment not in self.BASE_URLS:
            raise MpesaTransactionStatusConfigurationError(
                "M-Pesa environment must be sandbox or production."
            )

        required_values = {
            "shortcode": self.shortcode,
            "initiator name": self.initiator_name,
            "security credential": self.security_credential,
            "result URL": self.result_url,
            "timeout URL": self.timeout_url,
        }

        missing = [
            name
            for name, value in required_values.items()
            if not isinstance(value, str) or not value.strip()
        ]

        if missing:
            raise MpesaTransactionStatusConfigurationError(
                "Missing Transaction Status configuration: "
                + ", ".join(missing)
                + "."
            )

        for name, url in (
            ("result URL", self.result_url),
            ("timeout URL", self.timeout_url),
        ):
            if not url.startswith("https://"):
                raise MpesaTransactionStatusConfigurationError(
                    f"Transaction Status {name} must use HTTPS."
                )

        if (
            isinstance(self.timeout, bool)
            or not isinstance(self.timeout, (int, float))
            or self.timeout <= 0
        ):
            raise MpesaTransactionStatusConfigurationError(
                "M-Pesa request timeout must be positive."
            )

        if self._oauth_client is None:
            raise MpesaTransactionStatusConfigurationError(
                "An M-Pesa OAuth client must be provided."
            )

    @property
    def endpoint_url(self) -> str:
        return (
            f"{self.BASE_URLS[self.environment]}"
            f"{self.QUERY_PATH}"
        )

    def query_transaction_status(
        self,
        *,
        transaction_id: str,
        remarks: str = "DocuMindAI payment verification",
    ) -> MpesaTransactionStatusRequestResult:
        """Submit a status query for an existing M-Pesa receipt.

        An accepted request is not proof of payment. Daraja sends
        the actual transaction result asynchronously to result_url.
        """

        if (
            not isinstance(transaction_id, str)
            or not transaction_id.strip()
            or len(transaction_id.strip()) > 30
        ):
            raise MpesaTransactionStatusValidationError(
                "A valid M-Pesa transaction receipt is required."
            )

        if (
            not isinstance(remarks, str)
            or not remarks.strip()
            or len(remarks) > 100
        ):
            raise MpesaTransactionStatusValidationError(
                "Remarks must contain between 1 and 100 characters."
            )

        try:
            access_token = self._oauth_client.get_access_token()
        except MpesaOAuthError:
            raise

        payload = {
            "Initiator": self.initiator_name,
            "SecurityCredential": self.security_credential,
            "CommandID": self.COMMAND_ID,
            "TransactionID": transaction_id.strip(),
            "PartyA": self.shortcode,
            "IdentifierType": self.IDENTIFIER_TYPE_SHORTCODE,
            "ResultURL": self.result_url,
            "QueueTimeOutURL": self.timeout_url,
            "Remarks": remarks.strip(),
            "Occasion": "DocuMindAI",
        }

        try:
            response = self._http_client.post(
                self.endpoint_url,
                json=payload,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                timeout=self.timeout,
            )
        except httpx.TimeoutException as exc:
            raise MpesaTransactionStatusProviderError(
                "Daraja Transaction Status request timed out."
            ) from exc
        except httpx.RequestError as exc:
            raise MpesaTransactionStatusProviderError(
                "Could not connect to Daraja Transaction Status."
            ) from exc

        if response.status_code in {401, 403}:
            raise MpesaTransactionStatusAuthenticationError(
                "Daraja rejected Transaction Status authentication."
            )

        if response.status_code >= 500:
            raise MpesaTransactionStatusProviderError(
                "Daraja Transaction Status is temporarily unavailable."
            )

        if response.is_error:
            raise MpesaTransactionStatusProviderError(
                "Daraja rejected the Transaction Status request."
            )

        try:
            response_data: Any = response.json()
        except ValueError as exc:
            raise MpesaTransactionStatusProviderError(
                "Daraja returned invalid Transaction Status JSON."
            ) from exc

        if not isinstance(response_data, dict):
            raise MpesaTransactionStatusProviderError(
                "Daraja returned an invalid Transaction Status response."
            )

        response_code = str(response_data.get("ResponseCode", ""))

        if response_code != "0":
            raise MpesaTransactionStatusProviderError(
                "Daraja did not accept the Transaction Status request."
            )

        conversation_id = response_data.get("ConversationID")
        originator_conversation_id = response_data.get(
            "OriginatorConversationID"
        )

        if (
            not isinstance(conversation_id, str)
            or not conversation_id.strip()
            or not isinstance(originator_conversation_id, str)
            or not originator_conversation_id.strip()
        ):
            raise MpesaTransactionStatusProviderError(
                "Daraja response did not contain valid conversation IDs."
            )

        return MpesaTransactionStatusRequestResult(
            conversation_id=conversation_id,
            originator_conversation_id=originator_conversation_id,
            response_code=response_code,
            response_description=str(
                response_data.get("ResponseDescription", "")
            ),
        )

    def close(self) -> None:
        """Close the HTTP client if this service owns it."""

        if self._owns_http_client:
            self._http_client.close()

    def __enter__(self) -> "MpesaTransactionStatusClient":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()
