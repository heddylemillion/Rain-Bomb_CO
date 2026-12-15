"""Web Push subscriptions (no login, no personal data: CLAUDE.md iron rule 8)."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import ResponseMeta
from app.services.alerts.subscriptions import MAX_ENDPOINT_LENGTH, check_keys

# area.id is a 4-byte integer column.
AreaId = Annotated[int, Field(ge=1, le=2_147_483_647)]
Endpoint = Annotated[
    str,
    Field(
        min_length=1,
        max_length=MAX_ENDPOINT_LENGTH,
        description="PushSubscription.endpoint: an https URL on an allowed push service",
    ),
]
# Pushes a subscription may receive: the tambons it follows.
MAX_AREAS = 50


class VapidPublicKey(ResponseMeta):
    public_key: str = Field(
        description="The applicationServerKey for PushManager.subscribe(): base64url, "
        "65-byte uncompressed P-256 point",
        examples=[
            "BNXkhwwHDiDEdH3DLSg8C5Agq1zElIvPDXTodZnJW4epEa7scO7TPs3ctVCT0WV05IOZSxOG2dnDSAjI02tML6Q"
        ],
    )


class PushKeys(BaseModel):
    p256dh: str = Field(max_length=200, description="base64url, 65-byte P-256 public key")
    auth: str = Field(max_length=100, description="base64url, 16-byte auth secret")

    @model_validator(mode="after")
    def _well_formed(self) -> "PushKeys":
        check_keys(self.p256dh, self.auth)
        return self


class PushSubscribeRequest(BaseModel):
    """PushSubscription.toJSON() plus the tambons to follow (other keys are ignored)."""

    endpoint: Endpoint
    keys: PushKeys
    area_ids: list[AreaId] = Field(
        min_length=1,
        max_length=MAX_AREAS,
        description="Tambon codes to receive alerts for; duplicates are dropped",
    )


class PushSubscribeResponse(ResponseMeta):
    area_ids: list[int] = Field(
        description="The tambons now followed, in ascending order", examples=[[990101]]
    )
    created: bool = Field(
        description="False when an existing subscription was updated", examples=[True]
    )


class PushEndpointRequest(BaseModel):
    endpoint: Endpoint


class PushUnsubscribeResponse(ResponseMeta):
    deleted: bool = Field(
        description="False when there was no such subscription", examples=[True]
    )


class PushTestResponse(ResponseMeta):
    sent_at: datetime = Field(
        description="When the push service accepted the test push",
        examples=["2026-12-12T08:30:00Z"],
    )
