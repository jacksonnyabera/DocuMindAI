import base64
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from app.core.config import settings
from app.services.mpesa_oauth import MpesaOAuthClient, MpesaOAuthError


class MpesaSTKError(Exception):
    """Base exception for M-Pesa STK Push failures."""


class MpesaSTKConfigurationError(MpesaSTKError):
    """Raised when STK Push configuration is invalid."""


class MpesaSTKValidationError(MpesaSTKError):
    """Raised when STK Push input is invalid."""


class MpesaSTKAuthenticationError(MpesaSTKError):
    """Raised when Daraja rejects the STK Push access token."""


class MpesaSTKProviderError(MpesaSTKError):
    """Raised when Daraja cannot process an STK Push request."""


@dataclass(frozen=True, slots=True)
class MpesaSTKResult:
    """Identifiers and acknowledgement returned by Daraja."""

    merchant_request_id: str
    checkout_request_id: str
    response_code: str
    response_description: str
    customer_message: str | None = None

@dataclass(frozen=True, slots=True)
class MpesaSTKQueryResult:
    """Transaction status returned by a Daraja STK Query."""

    checkout_request_id: str
    response_code: str
    response_description: str
    result_code: str | None
    result_description: str | None
    merchant_request_id: str | None = None

    @property
    def is_successful(self) -> bool:
        return self.result_code == "0"

    @property
    def is_pending(self) -> bool:
        return self.result_code is None

class MpesaSTKClient:
    """Submit M-Pesa STK Push requests through Safaricom Daraja."""

    STK_PUSH_PATH = "/mpesa/stkpush/v1/processrequest"
    STK_QUERY_PATH = "/mpesa/stkpushquery/v1/query"
    TRANSACTION_TYPE = "CustomerPayBillOnline"
    BASE_URLS = {
        "sandbox": "https://sandbox.safaricom.co.ke",
        "production": "https://api.safaricom.co.ke",
    }
    NAIROBI_TIMEZONE = ZoneInfo("Africa/Nairobi")

    def __init__(
        self,
        *,
        oauth_client: MpesaOAuthClient | None = None,
        enabled: bool | None = None,
        environment: str | None = None,
        shortcode: str | None = None,
        passkey: str | None = None,
        callback_url: str | None = None,
        timeout: float | None = None,
        http_client: httpx.Client | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.enabled = settings.mpesa_enabled if enabled is None else enabled
        self.environment = (
            settings.mpesa_environment if environment is None else environment
        )
        self.shortcode = settings.mpesa_shortcode if shortcode is None else shortcode
        self.passkey = (
            settings.mpesa_passkey.get_secret_value()
            if passkey is None
            else passkey
        )
        self.callback_url = (
            settings.mpesa_callback_url if callback_url is None else callback_url
        )
        self.timeout = (
            settings.mpesa_timeout_seconds if timeout is None else timeout
        )

        self._clock = clock or (
            lambda: datetime.now(self.NAIROBI_TIMEZONE)
        )
        self._oauth_client = oauth_client
        self._owns_http_client = http_client is None
        self._http_client = http_client or httpx.Client(timeout=self.timeout)

        try:
            self._validate_configuration()
        except Exception:
            if self._owns_http_client:
                self._http_client.close()
            raise

    def _validate_configuration(self) -> None:
        if not self.enabled:
            raise MpesaSTKConfigurationError(
                "M-Pesa integration is disabled."
            )

        if self.environment not in self.BASE_URLS:
            raise MpesaSTKConfigurationError(
                "M-Pesa environment must be sandbox or production."
            )

        if not self.shortcode.strip():
            raise MpesaSTKConfigurationError(
                "M-Pesa shortcode is not configured."
            )

        if not self.passkey.strip():
            raise MpesaSTKConfigurationError(
                "M-Pesa passkey is not configured."
            )

        if not self.callback_url.startswith("https://"):
            raise MpesaSTKConfigurationError(
                "M-Pesa callback URL must use HTTPS."
            )

        if self.timeout <= 0:
            raise MpesaSTKConfigurationError(
                "M-Pesa request timeout must be positive."
            )

    @property
    def endpoint_url(self) -> str:
        return f"{self.BASE_URLS[self.environment]}{self.STK_PUSH_PATH}"

    @property
    def query_endpoint_url(self) -> str:
        return f"{self.BASE_URLS[self.environment]}{self.STK_QUERY_PATH}"

    @staticmethod
    def normalize_phone_number(phone_number: str) -> str:
        """Normalize a Kenyan mobile number to 254XXXXXXXXX."""

        if not isinstance(phone_number, str):
            raise MpesaSTKValidationError(
                "A valid Kenyan mobile number is required."
            )

        normalized = re.sub(r"[\s\-()]", "", phone_number.strip())

        if normalized.startswith("+"):
            normalized = normalized[1:]

        if normalized.startswith("0"):
            normalized = f"254{normalized[1:]}"

        if not re.fullmatch(r"254[17]\d{8}", normalized):
            raise MpesaSTKValidationError(
                "Enter a valid Kenyan mobile number, such as 254712345678."
            )

        return normalized

    def _generate_timestamp(self) -> str:
        now = self._clock()

        if now.tzinfo is None:
            now = now.replace(tzinfo=self.NAIROBI_TIMEZONE)

        return now.astimezone(self.NAIROBI_TIMEZONE).strftime(
            "%Y%m%d%H%M%S"
        )

    def _generate_password(self, timestamp: str) -> str:
        raw_password = f"{self.shortcode}{self.passkey}{timestamp}"
        encoded = base64.b64encode(raw_password.encode("utf-8"))
        return encoded.decode("ascii")

    def initiate_stk_push(
        self,
        *,
        phone_number: str,
        amount: int,
        account_reference: str,
        transaction_description: str,
    ) -> MpesaSTKResult:
        """Submit an STK Push request. This does not confirm payment."""

        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise MpesaSTKValidationError(
                "Payment amount must be a positive whole number."
            )

        if not account_reference or len(account_reference) > 12:
            raise MpesaSTKValidationError(
                "Account reference must contain between 1 and 12 characters."
            )

        if not transaction_description or len(transaction_description) > 13:
            raise MpesaSTKValidationError(
                "Transaction description must contain between 1 and 13 characters."
            )

        normalized_phone = self.normalize_phone_number(phone_number)
        timestamp = self._generate_timestamp()
        password = self._generate_password(timestamp)

        if self._oauth_client is None:
            raise MpesaSTKConfigurationError(
                "An M-Pesa OAuth client must be provided."
            )

        try:
            access_token = self._oauth_client.get_access_token()
        except MpesaOAuthError:
            raise

        payload = {
            "BusinessShortCode": self.shortcode,
            "Password": password,
            "Timestamp": timestamp,
            "TransactionType": self.TRANSACTION_TYPE,
            "Amount": amount,
            "PartyA": normalized_phone,
            "PartyB": self.shortcode,
            "PhoneNumber": normalized_phone,
            "CallBackURL": self.callback_url,
            "AccountReference": account_reference,
            "TransactionDesc": transaction_description,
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
            raise MpesaSTKProviderError(
                "Daraja STK Push request timed out."
            ) from exc
        except httpx.RequestError as exc:
            raise MpesaSTKProviderError(
                "Could not connect to Daraja STK Push."
            ) from exc

        if response.status_code in {401, 403}:
            raise MpesaSTKAuthenticationError(
                "Daraja rejected the STK Push authentication."
            )

        if response.status_code >= 500:
            raise MpesaSTKProviderError(
                "Daraja STK Push is temporarily unavailable."
            )

        if response.is_error:
            raise MpesaSTKProviderError(
                "Daraja rejected the STK Push request."
            )

        try:
            response_data: Any = response.json()
        except ValueError as exc:
            raise MpesaSTKProviderError(
                "Daraja returned invalid STK Push JSON."
            ) from exc

        if not isinstance(response_data, dict):
            raise MpesaSTKProviderError(
                "Daraja returned an invalid STK Push response."
            )

        response_code = str(response_data.get("ResponseCode", ""))

        if response_code != "0":
            raise MpesaSTKProviderError(
                "Daraja did not accept the STK Push request."
            )

        merchant_request_id = response_data.get("MerchantRequestID")
        checkout_request_id = response_data.get("CheckoutRequestID")

        if (
            not isinstance(merchant_request_id, str)
            or not merchant_request_id.strip()
            or not isinstance(checkout_request_id, str)
            or not checkout_request_id.strip()
        ):
            raise MpesaSTKProviderError(
                "Daraja response did not contain valid request identifiers."
            )

        return MpesaSTKResult(
            merchant_request_id=merchant_request_id,
            checkout_request_id=checkout_request_id,
            response_code=response_code,
            response_description=str(
                response_data.get("ResponseDescription", "")
            ),
            customer_message=(
                str(response_data["CustomerMessage"])
                if response_data.get("CustomerMessage") is not None
                else None
            ),
        )

    
    def query_stk_push_status(
        self,
        *,
        checkout_request_id: str,
    ) -> MpesaSTKQueryResult:
        """Query Daraja for the status of an existing STK Push."""

        if (
            not isinstance(checkout_request_id, str)
            or not checkout_request_id.strip()
        ):
            raise MpesaSTKValidationError(
                "A valid CheckoutRequestID is required."
            )

        if self._oauth_client is None:
            raise MpesaSTKConfigurationError(
                "An M-Pesa OAuth client must be provided."
            )

        timestamp = self._generate_timestamp()
        password = self._generate_password(timestamp)

        try:
            access_token = self._oauth_client.get_access_token()
        except MpesaOAuthError:
            raise

        payload = {
            "BusinessShortCode": self.shortcode,
            "Password": password,
            "Timestamp": timestamp,
            "CheckoutRequestID": checkout_request_id.strip(),
        }

        try:
            response = self._http_client.post(
                self.query_endpoint_url,
                json=payload,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                timeout=self.timeout,
            )
        except httpx.TimeoutException as exc:
            raise MpesaSTKProviderError(
                "Daraja STK Query request timed out."
            ) from exc
        except httpx.RequestError as exc:
            raise MpesaSTKProviderError(
                "Could not connect to Daraja STK Query."
            ) from exc

        if response.status_code in {401, 403}:
            raise MpesaSTKAuthenticationError(
                "Daraja rejected the STK Query authentication."
            )

        if response.status_code >= 500:
            raise MpesaSTKProviderError(
                "Daraja STK Query is temporarily unavailable."
            )

        if response.is_error:
            raise MpesaSTKProviderError(
                "Daraja rejected the STK Query request."
            )

        try:
            response_data: Any = response.json()
        except ValueError as exc:
            raise MpesaSTKProviderError(
                "Daraja returned invalid STK Query JSON."
            ) from exc

        if not isinstance(response_data, dict):
            raise MpesaSTKProviderError(
                "Daraja returned an invalid STK Query response."
            )

        response_code = str(response_data.get("ResponseCode", ""))

        if response_code != "0":
            raise MpesaSTKProviderError(
                "Daraja did not accept the STK Query request."
            )

        returned_checkout_id = response_data.get("CheckoutRequestID")

        if (
            returned_checkout_id is not None
            and returned_checkout_id != checkout_request_id.strip()
        ):
            raise MpesaSTKProviderError(
                "Daraja returned a mismatched CheckoutRequestID."
            )

        result_code_value = response_data.get("ResultCode")
        result_code = (
            str(result_code_value)
            if result_code_value is not None
            else None
        )

        result_description_value = response_data.get("ResultDesc")
        result_description = (
            str(result_description_value)
            if result_description_value is not None
            else None
        )

        merchant_request_id_value = response_data.get("MerchantRequestID")
        merchant_request_id = (
            str(merchant_request_id_value)
            if merchant_request_id_value is not None
            else None
        )

        return MpesaSTKQueryResult(
            checkout_request_id=checkout_request_id.strip(),
            response_code=response_code,
            response_description=str(
                response_data.get("ResponseDescription", "")
            ),
            result_code=result_code,
            result_description=result_description,
            merchant_request_id=merchant_request_id,
        )

    def close(self) -> None:
        """Close the HTTP client if this service owns it."""

        if self._owns_http_client:
            self._http_client.close()

    def __enter__(self) -> "MpesaSTKClient":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()