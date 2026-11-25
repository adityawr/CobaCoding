from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatMessageRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    message: str = Field(
        min_length=1,
        max_length=10_000,
    )


class ChatSessionCreatedResponse(BaseModel):
    session_id: str
    status: Literal["ACTIVE"]
    turn_count: int
    has_copilot_conversation: bool
    created_at: str
    last_activity_at: str
    expires_at: str


class ChatSessionStatusResponse(BaseModel):
    session_id: str
    status: Literal["ACTIVE"]
    turn_count: int
    has_copilot_conversation: bool
    created_at: str
    last_activity_at: str
    expires_at: str