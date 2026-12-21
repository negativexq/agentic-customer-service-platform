"""Operator views of business writes whose outcome is still unknown."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class UnknownOutcomeView(BaseModel):
    id: int
    operation: str
    idempotency_key: str
    customer_id: int
    customer_name: str
    conversation_id: str
    conversation_pk: int | None
    run_id: str
    evidence: Literal["committed", "not_committed", "in_flight"]
    first_seen_at: datetime
    owner_actor_id: str | None
    owned_by_me: bool


class ReconcileCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    result: Literal["committed", "not_committed"]
