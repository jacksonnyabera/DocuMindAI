import pytest
from pydantic import ValidationError

from app.schemas.mpesa_callback import (
    MpesaTransactionStatusCallbackRequest,
)


def make_callback(
    *,
    result_code=0,
    result_parameters=None,
):
    return {
        "Result": {
            "ResultType": 0,
            "ResultCode": result_code,
            "ResultDesc": "The service request is processed successfully.",
            "OriginatorConversationID": "originator-123",
            "ConversationID": "conversation-123",
            "TransactionID": "ABC123XYZ",
            "ResultParameters": result_parameters,
        }
    }


def test_successful_transaction_status_callback_is_parsed():
    payload = make_callback(
        result_parameters={
            "ResultParameter": [
                {"Key": "Amount", "Value": 1500},
                {"Key": "ReceiptNo", "Value": "ABC123XYZ"},
                {"Key": "TransactionStatus", "Value": "Completed"},
            ]
        }
    )

    callback = MpesaTransactionStatusCallbackRequest.model_validate(payload)
    result = callback.result

    assert result.result_code == 0
    assert result.transaction_id == "ABC123XYZ"
    assert result.conversation_id == "conversation-123"
    assert result.result_parameters.values_for("Amount") == [1500]
    assert result.result_parameters.values_for("ReceiptNo") == [
        "ABC123XYZ"
    ]


def test_failed_transaction_status_callback_is_parsed():
    callback = MpesaTransactionStatusCallbackRequest.model_validate(
        make_callback(result_code=1)
    )

    assert callback.result.result_code == 1
    assert callback.result.result_parameters is None


def test_missing_result_parameters_are_allowed():
    payload = make_callback()
    del payload["Result"]["ResultParameters"]

    callback = MpesaTransactionStatusCallbackRequest.model_validate(payload)

    assert callback.result.result_parameters is None


def test_duplicate_result_parameter_keys_are_preserved():
    payload = make_callback(
        result_parameters={
            "ResultParameter": [
                {"Key": "Amount", "Value": 1500},
                {"Key": "Amount", "Value": 2000},
            ]
        }
    )

    callback = MpesaTransactionStatusCallbackRequest.model_validate(payload)

    assert callback.result.result_parameters.values_for("Amount") == [
        1500,
        2000,
    ]


@pytest.mark.parametrize(
    "missing_field",
    [
        "ResultType",
        "ResultCode",
        "ResultDesc",
        "OriginatorConversationID",
        "ConversationID",
        "TransactionID",
    ],
)
def test_required_result_fields_cannot_be_missing(missing_field):
    payload = make_callback()
    del payload["Result"][missing_field]

    with pytest.raises(ValidationError):
        MpesaTransactionStatusCallbackRequest.model_validate(payload)


def test_invalid_transaction_id_is_rejected():
    payload = make_callback()
    payload["Result"]["TransactionID"] = ""

    with pytest.raises(ValidationError):
        MpesaTransactionStatusCallbackRequest.model_validate(payload)
