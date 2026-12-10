from datetime import datetime
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.services.mpesa_oauth import MpesaOAuthServiceError
from app.services.mpesa_stk import (
    MpesaSTKAuthenticationError,
    MpesaSTKClient,
    MpesaSTKConfigurationError,
    MpesaSTKProviderError,
    MpesaSTKValidationError,
)


NAIROBI = ZoneInfo("Africa/Nairobi")
FIXED_TIME = datetime(2026, 12, 9, 10, 30, 15, tzinfo=NAIROBI)


def create_stk_client(handler, **kwargs):
    transport = httpx.MockTransport(handler)
    http_client = httpx.Client(transport=transport)
    oauth_client = kwargs.pop("oauth_client", None) or Mock()
    oauth_client.get_access_token.return_value = "test-access-token"

    stk_client = MpesaSTKClient(
        enabled=True,
        environment=kwargs.pop("environment", "sandbox"),
        shortcode="174379",
        passkey="test-passkey",
        callback_url="https://example.com/api/payments/mpesa/callback",
        http_client=http_client,
        oauth_client=oauth_client,
        clock=lambda: FIXED_TIME,
        **kwargs,
    )
    return stk_client, http_client, oauth_client


def successful_response():
    return {
        "MerchantRequestID": "merchant-request-123",
        "CheckoutRequestID": "checkout-request-456",
        "ResponseCode": "0",
        "ResponseDescription": "Success. Request accepted for processing",
        "CustomerMessage": "Success. Request accepted for processing",
    }


def test_stk_push_sends_valid_request_and_returns_identifiers():
    captured = {}

    def handler(request):
        captured["url"] = str(request.url)
        captured["headers"] = request.headers
        captured["payload"] = request.read()
        return httpx.Response(200, json=successful_response())

    client, http_client, oauth = create_stk_client(handler)

    try:
        result = client.initiate_stk_push(
            phone_number="0712345678",
            amount=1500,
            account_reference="DOCUMIND01",
            transaction_description="Subscription",
        )

        assert result.checkout_request_id == "checkout-request-456"
        assert result.merchant_request_id == "merchant-request-123"
        assert result.response_code == "0"
        assert captured["url"] == (
            "https://sandbox.safaricom.co.ke"
            "/mpesa/stkpush/v1/processrequest"
        )
        assert captured["headers"]["Authorization"] == (
            "Bearer test-access-token"
        )

        import json

        payload = json.loads(captured["payload"])
        assert payload["BusinessShortCode"] == "174379"
        assert payload["Amount"] == 1500
        assert payload["PartyA"] == "254712345678"
        assert payload["PartyB"] == "174379"
        assert payload["PhoneNumber"] == "254712345678"
        assert payload["Timestamp"] == "20261209103015"
        assert payload["TransactionType"] == "CustomerPayBillOnline"
        assert payload["AccountReference"] == "DOCUMIND01"
        assert payload["TransactionDesc"] == "Subscription"
        assert payload["Password"]

        oauth.get_access_token.assert_called_once()
    finally:
        http_client.close()


@pytest.mark.parametrize(
    ("phone", "expected"),
    [
        ("0712345678", "254712345678"),
        ("0112345678", "254112345678"),
        ("254712345678", "254712345678"),
        ("+254712345678", "254712345678"),
        (" 0712 345 678 ", "254712345678"),
    ],
)
def test_phone_number_normalization(phone, expected):
    assert MpesaSTKClient.normalize_phone_number(phone) == expected


@pytest.mark.parametrize(
    "phone",
    [
        "123456789",
        "070000000",
        "254612345678",
        "+1 555 123 4567",
        "",
        "2547123456789",
    ],
)
def test_invalid_phone_number_is_rejected(phone):
    with pytest.raises(MpesaSTKValidationError):
        MpesaSTKClient.normalize_phone_number(phone)


@pytest.mark.parametrize("amount", [0, -1, 1.5, True, "100"])
def test_invalid_amount_is_rejected(amount):
    client, http_client, _ = create_stk_client(
        lambda request: httpx.Response(200, json=successful_response())
    )

    try:
        with pytest.raises(MpesaSTKValidationError):
            client.initiate_stk_push(
                phone_number="0712345678",
                amount=amount,
                account_reference="DOCUMIND01",
                transaction_description="Subscription",
            )
    finally:
        http_client.close()


def test_invalid_account_reference_is_rejected():
    client, http_client, _ = create_stk_client(
        lambda request: httpx.Response(200, json=successful_response())
    )

    try:
        with pytest.raises(MpesaSTKValidationError):
            client.initiate_stk_push(
                phone_number="0712345678",
                amount=100,
                account_reference="REFERENCE-TOO-LONG",
                transaction_description="Subscription",
            )
    finally:
        http_client.close()


def test_invalid_transaction_description_is_rejected():
    client, http_client, _ = create_stk_client(
        lambda request: httpx.Response(200, json=successful_response())
    )

    try:
        with pytest.raises(MpesaSTKValidationError):
            client.initiate_stk_push(
                phone_number="0712345678",
                amount=100,
                account_reference="DOCUMIND01",
                transaction_description="DescriptionTooLong",
            )
    finally:
        http_client.close()


def test_production_endpoint_is_selected():
    client, http_client, _ = create_stk_client(
        lambda request: httpx.Response(200, json=successful_response()),
        environment="production",
    )

    try:
        assert client.endpoint_url == (
            "https://api.safaricom.co.ke"
            "/mpesa/stkpush/v1/processrequest"
        )
    finally:
        http_client.close()


def test_disabled_integration_is_rejected():
    with pytest.raises(MpesaSTKConfigurationError):
        MpesaSTKClient(
            enabled=False,
            http_client=httpx.Client(),
        )


def test_http_401_is_reported_as_authentication_error():
    client, http_client, _ = create_stk_client(
        lambda request: httpx.Response(401, json={"error": "Unauthorized"})
    )

    try:
        with pytest.raises(MpesaSTKAuthenticationError):
            client.initiate_stk_push(
                phone_number="0712345678",
                amount=100,
                account_reference="DOCUMIND01",
                transaction_description="Subscription",
            )
    finally:
        http_client.close()


def test_http_503_is_reported_as_provider_error():
    client, http_client, _ = create_stk_client(
        lambda request: httpx.Response(503)
    )

    try:
        with pytest.raises(MpesaSTKProviderError):
            client.initiate_stk_push(
                phone_number="0712345678",
                amount=100,
                account_reference="DOCUMIND01",
                transaction_description="Subscription",
            )
    finally:
        http_client.close()


def test_nonzero_response_code_is_rejected():
    client, http_client, _ = create_stk_client(
        lambda request: httpx.Response(
            200,
            json={
                "ResponseCode": "1",
                "ResponseDescription": "Rejected",
            },
        )
    )

    try:
        with pytest.raises(MpesaSTKProviderError):
            client.initiate_stk_push(
                phone_number="0712345678",
                amount=100,
                account_reference="DOCUMIND01",
                transaction_description="Subscription",
            )
    finally:
        http_client.close()


def test_missing_checkout_identifier_is_rejected():
    client, http_client, _ = create_stk_client(
        lambda request: httpx.Response(
            200,
            json={
                "ResponseCode": "0",
                "MerchantRequestID": "merchant-request-123",
            },
        )
    )

    try:
        with pytest.raises(MpesaSTKProviderError):
            client.initiate_stk_push(
                phone_number="0712345678",
                amount=100,
                account_reference="DOCUMIND01",
                transaction_description="Subscription",
            )
    finally:
        http_client.close()


def test_oauth_failure_prevents_stk_request():
    oauth = Mock()
    oauth.get_access_token.side_effect = MpesaOAuthServiceError(
        "OAuth unavailable"
    )

    def handler(request):
        pytest.fail("STK Push request must not be sent when OAuth fails")

    client, http_client, _ = create_stk_client(
        handler,
        oauth_client=oauth,
    )

    try:
        with pytest.raises(MpesaOAuthServiceError):
            client.initiate_stk_push(
                phone_number="0712345678",
                amount=100,
                account_reference="DOCUMIND01",
                transaction_description="Subscription",
            )
    finally:
        http_client.close()

def test_stk_query_returns_successful_transaction_result():
    captured = {}

    def handler(request):
        import json

        captured["url"] = str(request.url)
        captured["headers"] = request.headers
        captured["payload"] = json.loads(request.read())

        return httpx.Response(
            200,
            json={
                "ResponseCode": "0",
                "ResponseDescription": "The service request has been accepted successfully",
                "MerchantRequestID": "merchant-request-123",
                "CheckoutRequestID": "checkout-request-456",
                "ResultCode": "0",
                "ResultDesc": "The service request is processed successfully.",
            },
        )

    client, http_client, oauth = create_stk_client(handler)

    try:
        result = client.query_stk_push_status(
            checkout_request_id="checkout-request-456"
        )

        assert result.checkout_request_id == "checkout-request-456"
        assert result.result_code == "0"
        assert result.is_successful is True
        assert result.is_pending is False
        assert captured["url"] == (
            "https://sandbox.safaricom.co.ke"
            "/mpesa/stkpushquery/v1/query"
        )
        assert captured["headers"]["Authorization"] == (
            "Bearer test-access-token"
        )
        assert captured["payload"]["BusinessShortCode"] == "174379"
        assert captured["payload"]["CheckoutRequestID"] == (
            "checkout-request-456"
        )
        assert captured["payload"]["Timestamp"] == "20261209103015"
        assert captured["payload"]["Password"]

        oauth.get_access_token.assert_called_once()
    finally:
        http_client.close()


def test_stk_query_without_result_code_remains_pending():
    client, http_client, _ = create_stk_client(
        lambda request: httpx.Response(
            200,
            json={
                "ResponseCode": "0",
                "ResponseDescription": "Request accepted",
                "CheckoutRequestID": "checkout-request-456",
            },
        )
    )

    try:
        result = client.query_stk_push_status(
            checkout_request_id="checkout-request-456"
        )

        assert result.result_code is None
        assert result.is_pending is True
        assert result.is_successful is False
    finally:
        http_client.close()


def test_stk_query_failed_transaction_is_not_successful():
    client, http_client, _ = create_stk_client(
        lambda request: httpx.Response(
            200,
            json={
                "ResponseCode": "0",
                "CheckoutRequestID": "checkout-request-456",
                "ResultCode": "1032",
                "ResultDesc": "Request cancelled by user.",
            },
        )
    )

    try:
        result = client.query_stk_push_status(
            checkout_request_id="checkout-request-456"
        )

        assert result.result_code == "1032"
        assert result.is_successful is False
        assert result.is_pending is False
    finally:
        http_client.close()


@pytest.mark.parametrize("checkout_request_id", ["", " ", None, 123])
def test_stk_query_rejects_invalid_checkout_request_id(
    checkout_request_id,
):
    client, http_client, oauth = create_stk_client(
        lambda request: pytest.fail(
            "Daraja must not be called with an invalid checkout ID"
        )
    )

    try:
        with pytest.raises(MpesaSTKValidationError):
            client.query_stk_push_status(
                checkout_request_id=checkout_request_id
            )

        oauth.get_access_token.assert_not_called()
    finally:
        http_client.close()


def test_stk_query_rejects_nonzero_response_code():
    client, http_client, _ = create_stk_client(
        lambda request: httpx.Response(
            200,
            json={
                "ResponseCode": "1",
                "ResponseDescription": "Query rejected",
            },
        )
    )

    try:
        with pytest.raises(MpesaSTKProviderError):
            client.query_stk_push_status(
                checkout_request_id="checkout-request-456"
            )
    finally:
        http_client.close()


def test_stk_query_rejects_mismatched_checkout_request_id():
    client, http_client, _ = create_stk_client(
        lambda request: httpx.Response(
            200,
            json={
                "ResponseCode": "0",
                "CheckoutRequestID": "another-checkout-request",
                "ResultCode": "0",
            },
        )
    )

    try:
        with pytest.raises(MpesaSTKProviderError):
            client.query_stk_push_status(
                checkout_request_id="checkout-request-456"
            )
    finally:
        http_client.close()
