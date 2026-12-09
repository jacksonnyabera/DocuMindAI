import httpx
import pytest

from app.services.mpesa_oauth import (
    MpesaOAuthAuthenticationError,
    MpesaOAuthClient,
    MpesaOAuthConfigurationError,
    MpesaOAuthServiceError,
)


def create_client(handler, *, clock=None, **kwargs):
    http_client = httpx.Client(
        transport=httpx.MockTransport(handler)
    )

    oauth = MpesaOAuthClient(
        enabled=True,
        environment="sandbox",
        consumer_key="test-consumer-key",
        consumer_secret="test-consumer-secret",
        client=http_client,
        **kwargs,
    )

    if clock is not None:
        oauth._clock = clock

    return oauth, http_client


def successful_response(request):
    return httpx.Response(
        200,
        json={
            "access_token": "test-access-token",
            "expires_in": "3600",
        },
    )


def test_oauth_requests_access_token():
    def handler(request):
        assert request.method == "GET"
        assert request.url.host == "sandbox.safaricom.co.ke"
        assert request.url.path == "/oauth/v1/generate"
        assert request.url.params["grant_type"] == "client_credentials"
        assert request.headers["Authorization"].startswith("Basic ")
        return successful_response(request)

    oauth, http_client = create_client(handler)

    try:
        token = oauth.get_access_token()

        assert token == "test-access-token"
    finally:
        http_client.close()


def test_oauth_uses_production_endpoint():
    def handler(request):
        assert request.url.host == "api.safaricom.co.ke"
        return successful_response(request)

    http_client = httpx.Client(
        transport=httpx.MockTransport(handler)
    )

    oauth = MpesaOAuthClient(
        enabled=True,
        environment="production",
        consumer_key="test-consumer-key",
        consumer_secret="test-consumer-secret",
        client=http_client,
    )

    try:
        assert oauth.get_access_token() == "test-access-token"
    finally:
        http_client.close()


def test_oauth_caches_access_token():
    request_count = 0

    def handler(request):
        nonlocal request_count
        request_count += 1
        return successful_response(request)

    oauth, http_client = create_client(handler)

    try:
        first_token = oauth.get_access_token()
        second_token = oauth.get_access_token()

        assert first_token == second_token
        assert request_count == 1
    finally:
        http_client.close()


def test_oauth_refreshes_token_before_expiry():
    request_count = 0
    current_time = [1000.0]

    def handler(request):
        nonlocal request_count
        request_count += 1

        return httpx.Response(
            200,
            json={
                "access_token": f"token-{request_count}",
                "expires_in": "120",
            },
        )

    oauth, http_client = create_client(
        handler,
        clock=lambda: current_time[0],
    )

    try:
        first_token = oauth.get_access_token()

        assert first_token == "token-1"

        # The 60-second safety margin means this token
        # is cached for only 60 seconds.
        current_time[0] += 61

        second_token = oauth.get_access_token()

        assert second_token == "token-2"
        assert request_count == 2
    finally:
        http_client.close()


def test_oauth_rejects_disabled_integration():
    with pytest.raises(
        MpesaOAuthConfigurationError,
        match="disabled",
    ):
        MpesaOAuthClient(
            enabled=False,
            consumer_key="test-key",
            consumer_secret="test-secret",
        )


def test_oauth_rejects_missing_credentials():
    with pytest.raises(
        MpesaOAuthConfigurationError,
        match="consumer key",
    ):
        MpesaOAuthClient(
            enabled=True,
            consumer_key="",
            consumer_secret="test-secret",
        )


def test_oauth_rejects_invalid_environment():
    with pytest.raises(
        MpesaOAuthConfigurationError,
        match="environment",
    ):
        MpesaOAuthClient(
            enabled=True,
            environment="invalid",
            consumer_key="test-key",
            consumer_secret="test-secret",
        )


def test_oauth_handles_invalid_credentials():
    def handler(request):
        return httpx.Response(401, json={"error": "invalid_client"})

    oauth, http_client = create_client(handler)

    try:
        with pytest.raises(MpesaOAuthAuthenticationError):
            oauth.get_access_token()
    finally:
        http_client.close()


def test_oauth_handles_server_error():
    def handler(request):
        return httpx.Response(503, json={"error": "unavailable"})

    oauth, http_client = create_client(handler)

    try:
        with pytest.raises(MpesaOAuthServiceError):
            oauth.get_access_token()
    finally:
        http_client.close()


def test_oauth_handles_invalid_json():
    def handler(request):
        return httpx.Response(
            200,
            content=b"not-json",
            headers={"Content-Type": "application/json"},
        )

    oauth, http_client = create_client(handler)

    try:
        with pytest.raises(
            MpesaOAuthServiceError,
            match="invalid JSON",
        ):
            oauth.get_access_token()
    finally:
        http_client.close()


def test_oauth_handles_missing_access_token():
    def handler(request):
        return httpx.Response(
            200,
            json={"expires_in": "3600"},
        )

    oauth, http_client = create_client(handler)

    try:
        with pytest.raises(
            MpesaOAuthServiceError,
            match="access token",
        ):
            oauth.get_access_token()
    finally:
        http_client.close()


def test_oauth_handles_invalid_expiry():
    def handler(request):
        return httpx.Response(
            200,
            json={
                "access_token": "test-token",
                "expires_in": "invalid",
            },
        )

    oauth, http_client = create_client(handler)

    try:
        with pytest.raises(
            MpesaOAuthServiceError,
            match="expiry",
        ):
            oauth.get_access_token()
    finally:
        http_client.close()


def test_oauth_handles_network_error():
    def handler(request):
        raise httpx.ConnectError("Connection failed", request=request)

    oauth, http_client = create_client(handler)

    try:
        with pytest.raises(
            MpesaOAuthServiceError,
            match="connect",
        ):
            oauth.get_access_token()
    finally:
        http_client.close()


def test_oauth_handles_timeout():
    def handler(request):
        raise httpx.ReadTimeout("Request timed out", request=request)

    oauth, http_client = create_client(handler)

    try:
        with pytest.raises(
            MpesaOAuthServiceError,
            match="timed out",
        ):
            oauth.get_access_token()
    finally:
        http_client.close()
