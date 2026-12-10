import httpx
import pytest
from unittest.mock import Mock

from app.services.mpesa_oauth import MpesaOAuthServiceError
from app.services.mpesa_transaction_status import (
    MpesaTransactionStatusAuthenticationError,
    MpesaTransactionStatusClient,
    MpesaTransactionStatusConfigurationError,
    MpesaTransactionStatusProviderError,
    MpesaTransactionStatusValidationError,
)

def create_client(
    handler,
    *,
    oauth=None,
    environment="sandbox",
    **kwargs,
):
    http_client = httpx.Client(
        transport=httpx.MockTransport(handler)
    )
    oauth_client = oauth or Mock()
    oauth_client.get_access_token.return_value = "test-access-token"

    client = MpesaTransactionStatusClient(
        enabled=True,
        environment=environment,
        shortcode="174379",
        initiator_name="test-initiator",
        security_credential="test-encrypted-credential",
        result_url="https://example.com/result",
        timeout_url="https://example.com/timeout",
        oauth_client=oauth_client,
        http_client=http_client,
        **kwargs,
    )
    return client

def test_transaction_status_sends_valid_request():
    captured = {}

    def handler(request):
        import json

        captured["url"] = str(request.url)
        captured["headers"] = request.headers
        captured["payload"] = json.loads(request.read())

        return httpx.Response(
            200,
            json={
                "ConversationID": "conversation-123",
                "OriginatorConversationID": "originator-456",
                "ResponseCode": "0",
                "ResponseDescription": "Accepted",
            },
        )

    client = create_client(handler)

    try:
        result = client.query_transaction_status(
            transaction_id="ABC123XYZ"
        )

        assert result.conversation_id == "conversation-123"
        assert result.originator_conversation_id == "originator-456"
        assert result.response_code == "0"
        assert result.is_accepted is True

        assert captured["url"] == (
            "https://sandbox.safaricom.co.ke"
            "/mpesa/transactionstatus/v1/query"
        )

        assert captured["headers"]["Authorization"] == (
            "Bearer test-access-token"
        )

        payload = captured["payload"]

        assert payload["Initiator"] == "test-initiator"
        assert payload["SecurityCredential"] == (
            "test-encrypted-credential"
        )
        assert payload["CommandID"] == "TransactionStatusQuery"
        assert payload["TransactionID"] == "ABC123XYZ"
        assert payload["PartyA"] == "174379"
        assert payload["IdentifierType"] == 4
        assert payload["ResultURL"].startswith("https://")
        assert payload["QueueTimeOutURL"].startswith("https://")

        client._oauth_client.get_access_token.assert_called_once()
    finally:
        client._http_client.close()


@pytest.mark.parametrize(
    "transaction_id",
    ["", " ", None, 123, "A" * 31],
)
def test_invalid_transaction_id_is_rejected(transaction_id):
    client = create_client(
        lambda request: pytest.fail(
            "Daraja must not be called with an invalid receipt."
        )
    )

    try:
        with pytest.raises(MpesaTransactionStatusValidationError):
            client.query_transaction_status(
                transaction_id=transaction_id
            )

        client._oauth_client.get_access_token.assert_not_called()
    finally:
        client._http_client.close()


@pytest.mark.parametrize(
    "remarks",
    ["", " ", None, "R" * 101],
)
def test_invalid_remarks_are_rejected(remarks):
    client = create_client(
        lambda request: pytest.fail(
            "Daraja must not be called with invalid remarks."
        )
    )

    try:
        with pytest.raises(MpesaTransactionStatusValidationError):
            client.query_transaction_status(
                transaction_id="ABC123XYZ",
                remarks=remarks,
            )

        client._oauth_client.get_access_token.assert_not_called()
    finally:
        client._http_client.close()


def test_disabled_integration_is_rejected():
    with pytest.raises(MpesaTransactionStatusConfigurationError):
        MpesaTransactionStatusClient(
            enabled=False,
            http_client=httpx.Client(),
        )


def test_missing_initiator_is_rejected():
    with pytest.raises(MpesaTransactionStatusConfigurationError):
        MpesaTransactionStatusClient(
            enabled=True,
            shortcode="174379",
            initiator_name="",
            security_credential="credential",
            result_url="https://example.com/result",
            timeout_url="https://example.com/timeout",
            oauth_client=Mock(),
            http_client=httpx.Client(),
        )


def test_http_401_is_authentication_error():
    client = create_client(
        lambda request: httpx.Response(401)
    )

    try:
        with pytest.raises(MpesaTransactionStatusAuthenticationError):
            client.query_transaction_status(
                transaction_id="ABC123XYZ"
            )
    finally:
        client._http_client.close()


def test_http_503_is_provider_error():
    client = create_client(
        lambda request: httpx.Response(503)
    )

    try:
        with pytest.raises(MpesaTransactionStatusProviderError):
            client.query_transaction_status(
                transaction_id="ABC123XYZ"
            )
    finally:
        client._http_client.close()


def test_nonzero_response_code_is_rejected():
    client = create_client(
        lambda request: httpx.Response(
            200,
            json={
                "ResponseCode": "1",
                "ResponseDescription": "Rejected",
            },
        )
    )

    try:
        with pytest.raises(MpesaTransactionStatusProviderError):
            client.query_transaction_status(
                transaction_id="ABC123XYZ"
            )
    finally:
        client._http_client.close()


def test_missing_conversation_ids_are_rejected():
    client = create_client(
        lambda request: httpx.Response(
            200,
            json={"ResponseCode": "0"},
        )
    )

    try:
        with pytest.raises(MpesaTransactionStatusProviderError):
            client.query_transaction_status(
                transaction_id="ABC123XYZ"
            )
    finally:
        client._http_client.close()


def test_invalid_json_is_rejected():
    client = create_client(
        lambda request: httpx.Response(
            200,
            content=b"not-json",
            headers={"Content-Type": "application/json"},
        )
    )

    try:
        with pytest.raises(MpesaTransactionStatusProviderError):
            client.query_transaction_status(
                transaction_id="ABC123XYZ"
            )
    finally:
        client._http_client.close()


def test_oauth_failure_prevents_transaction_status_request():
    oauth = Mock()
    oauth.get_access_token.side_effect = MpesaOAuthServiceError(
        "OAuth unavailable"
    )

    client = create_client(
        lambda request: pytest.fail(
            "Daraja must not be called when OAuth fails."
        ),
        oauth=oauth,
    )

    try:
        with pytest.raises(MpesaOAuthServiceError):
            client.query_transaction_status(
                transaction_id="ABC123XYZ"
            )
    finally:
        client._http_client.close()


def test_production_endpoint_is_selected():
    client = create_client(
        lambda request: httpx.Response(
            200,
            json={
                "ConversationID": "conversation-123",
                "OriginatorConversationID": "originator-456",
                "ResponseCode": "0",
            },
        ),
        environment="production",
    )

    try:
        assert client.endpoint_url == (
            "https://api.safaricom.co.ke"
            "/mpesa/transactionstatus/v1/query"
        )
    finally:
        client._http_client.close()
