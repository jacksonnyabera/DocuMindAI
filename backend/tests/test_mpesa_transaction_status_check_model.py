import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.mpesa_transaction_status_check import (
    MpesaTransactionStatusCheck,
)


def test_transaction_status_check_model_has_expected_table():
    assert MpesaTransactionStatusCheck.__tablename__ == (
        "mpesa_transaction_status_checks"
    )

    columns = MpesaTransactionStatusCheck.__table__.columns

    assert "payment_id" in columns
    assert "transaction_id" in columns
    assert "originator_conversation_id" in columns
    assert "conversation_id" in columns
    assert "status" in columns
    assert "result_code" in columns
    assert "callback_received_at" in columns


def test_transaction_status_check_has_unique_conversation_constraints():
    constraints = {
        constraint.name
        for constraint in MpesaTransactionStatusCheck.__table__.constraints
    }

    assert "uq_mpesa_status_originator_conversation" in constraints
    assert "uq_mpesa_status_conversation" in constraints


def test_transaction_status_check_has_status_constraint():
    constraints = {
        constraint.name
        for constraint in MpesaTransactionStatusCheck.__table__.constraints
    }

    assert "ck_mpesa_status_check_status_valid" in constraints


def test_transaction_status_check_has_payment_foreign_key():
    foreign_keys = MpesaTransactionStatusCheck.__table__.foreign_keys

    assert any(
        foreign_key.target_fullname == "payments.id"
        for foreign_key in foreign_keys
    )


def test_transaction_status_check_defaults_to_requesting():
    column = MpesaTransactionStatusCheck.__table__.columns["status"]

    assert column.default.arg == "requesting"
    assert str(column.server_default.arg) == "'requesting'"


def test_transaction_status_check_uses_uuid_primary_key():
    column = MpesaTransactionStatusCheck.__table__.columns["id"]

    assert column.primary_key is True
    assert column.default is not None

