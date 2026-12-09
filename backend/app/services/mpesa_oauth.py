import threading
import time
from collections.abc import Callable

import httpx

from app.core.config import settings


class MpesaOAuthError(Exception):
    """Base exception for M-Pesa OAuth failures."""


class MpesaOAuthConfigurationError(MpesaOAuthError):
    """Raised when M-Pesa OAuth configuration is missing or disabled."""


class MpesaOAuthAuthenticationError(MpesaOAuthError):
    """Raised when Daraja rejects OAuth authentication."""


class MpesaOAuthServiceError(MpesaOAuthError):
    """Raised when Daraja OAuth is unavailable or returns an invalid response."""


class MpesaOAuthClient:
    """Retrieve and cache Daraja OAuth access tokens."""

    TOKEN_PATH = "/oauth/v1/generate"
    GRANT_TYPE = "client_credentials"
    EXPIRY_SAFETY_MARGIN_SECONDS = 60

    BASE_URLS = {
        "sandbox": "https://sandbox.safaricom.co.ke",
        "production": "https://api.safaricom.co.ke",
    }

    def __init__(
        self,
        *,
        enabled: bool | None = None,
        environment: str | None = None,
        consumer_key: str | None = None,
        consumer_secret: str | None = None,
        timeout: float | None = None,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.enabled = (
            settings.mpesa_enabled if enabled is None else enabled
        )
        self.environment = (
            settings.mpesa_environment
            if environment is None
            else environment
        )
        self.consumer_key = (
            settings.mpesa_consumer_key.get_secret_value()
            if consumer_key is None
            else consumer_key
        )
        self.consumer_secret = (
            settings.mpesa_consumer_secret.get_secret_value()
            if consumer_secret is None
            else consumer_secret
        )
        self.timeout = (
            settings.mpesa_timeout_seconds if timeout is None else timeout
        )

        self._clock = clock
        self._access_token: str | None = None
        self._token_expires_at = 0.0
        self._lock = threading.Lock()

        self._validate_configuration()

        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=self.timeout)

    def _validate_configuration(self) -> None:
        if not self.enabled:
            raise MpesaOAuthConfigurationError(
                "M-Pesa integration is disabled."
            )

        if self.environment not in self.BASE_URLS:
            raise MpesaOAuthConfigurationError(
                "M-Pesa environment must be sandbox or production."
            )

        if not self.consumer_key.strip():
            raise MpesaOAuthConfigurationError(
                "M-Pesa consumer key is not configured."
            )

        if not self.consumer_secret.strip():
            raise MpesaOAuthConfigurationError(
                "M-Pesa consumer secret is not configured."
            )

        if self.timeout <= 0:
            raise MpesaOAuthConfigurationError(
                "M-Pesa request timeout must be positive."
            )

    @property
    def token_url(self) -> str:
        base_url = self.BASE_URLS[self.environment]
        return (
            f"{base_url}{self.TOKEN_PATH}"
            f"?grant_type={self.GRANT_TYPE}"
        )

    def get_access_token(self) -> str:
        """Return a valid cached token or request a new one."""

        with self._lock:
            now = self._clock()

            if (
                self._access_token is not None
                and now < self._token_expires_at
            ):
                return self._access_token

            return self._request_access_token()

    def _request_access_token(self) -> str:
        try:
            response = self._client.get(
                self.token_url,
                auth=(self.consumer_key, self.consumer_secret),
                headers={"Accept": "application/json"},
                timeout=self.timeout,
            )
        except httpx.TimeoutException as exc:
            raise MpesaOAuthServiceError(
                "Daraja OAuth request timed out."
            ) from exc
        except httpx.RequestError as exc:
            raise MpesaOAuthServiceError(
                "Could not connect to Daraja OAuth."
            ) from exc

        if response.status_code in {401, 403}:
            raise MpesaOAuthAuthenticationError(
                "Daraja rejected the OAuth credentials."
            )

        if response.status_code >= 500:
            raise MpesaOAuthServiceError(
                "Daraja OAuth is temporarily unavailable."
            )

        if response.is_error:
            raise MpesaOAuthServiceError(
                "Daraja OAuth returned an unsuccessful response."
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise MpesaOAuthServiceError(
                "Daraja OAuth returned invalid JSON."
            ) from exc

        if not isinstance(payload, dict):
            raise MpesaOAuthServiceError(
                "Daraja OAuth returned an invalid response."
            )

        access_token = payload.get("access_token")
        expires_in = payload.get("expires_in")

        if not isinstance(access_token, str) or not access_token.strip():
            raise MpesaOAuthServiceError(
                "Daraja OAuth response did not contain an access token."
            )

        try:
            expires_in_seconds = float(expires_in)
        except (TypeError, ValueError) as exc:
            raise MpesaOAuthServiceError(
                "Daraja OAuth response contained an invalid token expiry."
            ) from exc

        if expires_in_seconds <= 0:
            raise MpesaOAuthServiceError(
                "Daraja OAuth returned an expired or invalid token."
            )

        self._access_token = access_token.strip()

        cache_duration = max(
            0.0,
            expires_in_seconds - self.EXPIRY_SAFETY_MARGIN_SECONDS,
        )

        self._token_expires_at = self._clock() + cache_duration

        return self._access_token

    def close(self) -> None:
        """Close the HTTP client if this service owns it."""

        if self._owns_client:
            self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
