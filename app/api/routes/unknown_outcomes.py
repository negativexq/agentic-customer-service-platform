"""Operator reconciliation of business writes whose outcome is unknown."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import require_support_operator
from app.auth.models import Principal
from app.auth.scope import operator_customer_filter, operator_may_access
from app.core.database import get_db
from app.models.entities import Conversation, Customer
from app.services.unknown_outcomes import (
    OutcomeContradictedError,
    OutcomeInFlightError,
    OutcomeNotOpenError,
    OutcomeOwnedError,
    UnknownOutcome,
    claim,
    evidence,
    get_open,
    list_open,
    reconcile,
)
from app.ui.unknown_outcome_schemas import ReconcileCommand, UnknownOutcomeView

router = APIRouter(tags=["unknown-outcomes"])


def _tenant(principal: Principal) -> str:
    return principal.tenant_id or "default"


def _view(session: Session, outcome: UnknownOutcome, principal: Principal) -> UnknownOutcomeView:
    attempt = outcome.attempt
    customer = session.get(Customer, attempt.effective_customer_id)
    conversation_pk = session.scalar(
        select(Conversation.id).where(
            Conversation.tenant_id == attempt.tenant_id,
            Conversation.customer_id == attempt.effective_customer_id,
            Conversation.conversation_id == attempt.conversation_id,
        )
    )
    return UnknownOutcomeView(
        id=attempt.id,
        operation=attempt.tool_name,
        idempotency_key=outcome.idempotency_key,
        customer_id=attempt.effective_customer_id,
        customer_name=(customer.name if customer else f"Customer #{attempt.effective_customer_id}"),
        conversation_id=attempt.conversation_id,
        conversation_pk=conversation_pk,
        run_id=attempt.agent_run_id,
        evidence=evidence(session, outcome),
        first_seen_at=attempt.created_at,
        owner_actor_id=outcome.owner_actor_id,
        owned_by_me=outcome.owner_actor_id == principal.actor_id,
    )


def _open_or_404(session: Session, principal: Principal, outcome_id: int) -> UnknownOutcome:
    outcome = get_open(session, tenant_id=_tenant(principal), outcome_id=outcome_id)
    if outcome is None or not operator_may_access(principal, outcome.attempt.effective_customer_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outcome not found.")
    return outcome


def _conflict(session: Session, detail: str) -> HTTPException:
    session.rollback()
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


@router.get("/operator/unknown-outcomes", response_model=list[UnknownOutcomeView])
def list_unknown_outcomes(
    limit: int = Query(default=50, ge=1, le=100),
    principal: Principal = Depends(require_support_operator),
    session: Session = Depends(get_db),
) -> list[UnknownOutcomeView]:
    outcomes = list_open(
        session,
        tenant_id=_tenant(principal),
        customer_ids=operator_customer_filter(principal),
        limit=limit,
    )
    return [_view(session, outcome, principal) for outcome in outcomes]


@router.post(
    "/operator/unknown-outcomes/{outcome_id}/claim", status_code=status.HTTP_204_NO_CONTENT
)
def claim_unknown_outcome(
    outcome_id: int,
    principal: Principal = Depends(require_support_operator),
    session: Session = Depends(get_db),
) -> None:
    outcome = _open_or_404(session, principal, outcome_id)
    try:
        claim(session, outcome, operator_id=principal.actor_id)
    except OutcomeOwnedError as error:
        raise _conflict(session, "Another operator owns this outcome.") from error
    except OutcomeNotOpenError as error:
        raise _conflict(session, "This outcome is already reconciled.") from error


@router.post(
    "/operator/unknown-outcomes/{outcome_id}/reconcile", status_code=status.HTTP_204_NO_CONTENT
)
def reconcile_unknown_outcome(
    outcome_id: int,
    command: ReconcileCommand,
    principal: Principal = Depends(require_support_operator),
    session: Session = Depends(get_db),
) -> None:
    """Close an outcome with the result the operator verified; never replays the write."""

    outcome = _open_or_404(session, principal, outcome_id)
    try:
        reconcile(session, outcome, operator_id=principal.actor_id, result=command.result)
    except OutcomeOwnedError as error:
        raise _conflict(session, "Another operator owns this outcome.") from error
    except OutcomeNotOpenError as error:
        raise _conflict(session, "This outcome is already reconciled.") from error
    except OutcomeInFlightError as error:
        raise _conflict(
            session, "The earlier attempt may still commit. Wait, then check again."
        ) from error
    except OutcomeContradictedError as error:
        raise _conflict(session, str(error)) from error
