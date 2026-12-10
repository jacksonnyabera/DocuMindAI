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