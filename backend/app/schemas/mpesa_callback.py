from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class MpesaCallbackMetadataItem(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    name: str = Field(alias="Name", min_length=1, max_length=100)
    value: Any = Field(alias="Value")


class MpesaCallbackMetadata(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    items: list[MpesaCallbackMetadataItem] = Field(
        default_factory=list,
        alias="Item",
    )

    def values_for(self, name: str) -> list[Any]:
        return [
            item.value
            for item in self.items
            if item.name == name
        ]


class MpesaSTKCallback(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    merchant_request_id: str = Field(
        alias="MerchantRequestID",
        min_length=1,
        max_length=100,
    )

    checkout_request_id: str = Field(
        alias="CheckoutRequestID",
        min_length=1,
        max_length=100,
    )

    result_code: int = Field(alias="ResultCode")

    result_description: str = Field(
        alias="ResultDesc",
        min_length=1,
        max_length=500,
    )

    callback_metadata: MpesaCallbackMetadata | None = Field(
        default=None,
        alias="CallbackMetadata",
    )


class MpesaCallbackBody(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    stk_callback: MpesaSTKCallback = Field(alias="stkCallback")


class MpesaCallbackRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    body: MpesaCallbackBody = Field(alias="Body")

class MpesaTransactionStatusResultParameter(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    key: str = Field(alias="Key", min_length=1, max_length=100)
    value: Any = Field(default=None, alias="Value")


class MpesaTransactionStatusResultParameters(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    items: list[MpesaTransactionStatusResultParameter] = Field(
        default_factory=list,
        alias="ResultParameter",
    )

    def values_for(self, key: str) -> list[Any]:
        return [
            item.value
            for item in self.items
            if item.key == key
        ]


class MpesaTransactionStatusResult(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    result_type: int = Field(alias="ResultType")
    result_code: int = Field(alias="ResultCode")
    result_description: str = Field(
        alias="ResultDesc",
        min_length=1,
        max_length=1024,
    )
    originator_conversation_id: str = Field(
        alias="OriginatorConversationID",
        min_length=1,
        max_length=100,
    )
    conversation_id: str = Field(
        alias="ConversationID",
        min_length=1,
        max_length=100,
    )
    transaction_id: str = Field(
        alias="TransactionID",
        min_length=1,
        max_length=30,
    )
    result_parameters: MpesaTransactionStatusResultParameters | None = Field(
        default=None,
        alias="ResultParameters",
    )


class MpesaTransactionStatusCallbackRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    result: MpesaTransactionStatusResult = Field(alias="Result")
