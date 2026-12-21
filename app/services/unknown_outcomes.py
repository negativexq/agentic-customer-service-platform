"""Unknown write outcomes: which are open, who owns them, and what reconciliation proved.

An outcome is open when the audit trail holds an ``attempted`` business write with no
``success`` or ``failure`` after it. That covers the recorded ``unknown`` event, and also the
cases where the same outage, or a crash, prevented recording anything further.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import Select, and_, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased, sessionmaker

from app.core.config import get_settings
from app.core.time import utc_now_naive
from app.models.entities import (
    BusinessActionReceipt,
    PolicyAuditRecord,
    WriteOutcomeReconciliation,
)
from app.observability.metrics import UnknownOutcomeSummary

ReconciledResult = Literal["committed", "not_committed"]
Evidence = Literal["committed", "not_committed", "in_flight"]

# Added to the statement timeout: clock differences and the time to start the transaction.
_SETTLE_MARGIN_SECONDS = 20.0


class OutcomeNotOpenError(Exception):
    """The outcome is already reconciled, or never was unknown."""


class OutcomeOwnedError(Exception):
    """Another operator owns this outcome."""


class OutcomeInFlightError(Exception):
    """The earlier attempt may still commit, so a missing receipt proves nothing yet."""


class OutcomeContradictedError(Exception):
    """The stated result disagrees with the idempotency receipt."""


@dataclass(frozen=True, slots=True)
class UnknownOutcome:
    attempt: PolicyAuditRecord
    idempotency_key: str
    owner_actor_id: str | None


def settle_period() -> timedelta:
    """How long an attempt's statements may run, including any wait for a lock."""

    return timedelta(seconds=get_settings().database_query_timeout_seconds + _SETTLE_MARGIN_SECONDS)


def _open_attempts(now: datetime) -> Select[tuple[PolicyAuditRecord]]:
    attempt = PolicyAuditRecord
    later = aliased(PolicyAuditRecord)
    same_write = and_(
        later.tenant_id == attempt.tenant_id,
        later.actor_id == attempt.actor_id,
        later.tool_name == attempt.tool_name,
        later.action_id == attempt.action_id,
        later.stage == "execution",
    )
    finished = (
        select(later.id)
        .where(
            same_write,
            or_(
                # A success in any run answers the question; a failure only ends its own run.
                later.execution_status == "success",
                and_(
                    later.execution_status == "failure",
                    later.agent_run_id == attempt.agent_run_id,
                ),
            ),
        )
        .exists()
    )
    reported = (
        select(later.id)
        .where(
            same_write,
            later.execution_status == "unknown",
            later.agent_run_id == attempt.agent_run_id,
        )
        .exists()
    )
    reconciled = (
        select(WriteOutcomeReconciliation.id)
        .where(
            WriteOutcomeReconciliation.tenant_id == attempt.tenant_id,
            WriteOutcomeReconciliation.actor_id == attempt.actor_id,
            WriteOutcomeReconciliation.operation == attempt.tool_name,
            WriteOutcomeReconciliation.idempotency_key == attempt.action_id,
            WriteOutcomeReconciliation.result.is_not(None),
        )
        .exists()
    )
    return select(attempt).where(
        attempt.execution_status == "attempted",
        attempt.stage == "execution",
        attempt.action_id.is_not(None),
        ~finished,
        ~reconciled,
        # Without an "unknown" event the write may simply still be running.
        or_(reported, attempt.created_at < now - settle_period()),
    )


def summarize_open(session: Session) -> UnknownOutcomeSummary:
    now = utc_now_naive()
    attempts = _open_attempts(now).subquery()
    count, oldest = session.execute(
        select(func.count(), func.min(attempts.c.created_at)).select_from(attempts)
    ).one()
    age = 0.0 if oldest is None else max(0.0, (now - oldest).total_seconds())
    return UnknownOutcomeSummary(unresolved=count, oldest_age_seconds=age)


def build_summary_reader(
    factory: sessionmaker[Session],
) -> Callable[[], UnknownOutcomeSummary]:
    def read() -> UnknownOutcomeSummary:
        with factory() as session:
            return summarize_open(session)

    return read


def list_open(
    session: Session, *, tenant_id: str, customer_ids: Sequence[int] | None, limit: int
) -> list[UnknownOutcome]:
    """Oldest first: the customer who has waited longest is the most urgent."""

    statement = _open_attempts(utc_now_naive()).where(PolicyAuditRecord.tenant_id == tenant_id)
    if customer_ids is not None:
        statement = statement.where(PolicyAuditRecord.effective_customer_id.in_(customer_ids))
    attempts = session.scalars(
        statement.order_by(PolicyAuditRecord.created_at, PolicyAuditRecord.id).limit(limit)
    ).all()
    return [_with_owner(session, attempt) for attempt in attempts]


def get_open(session: Session, *, tenant_id: str, outcome_id: int) -> UnknownOutcome | None:
    attempt = session.scalar(
        _open_attempts(utc_now_naive()).where(
            PolicyAuditRecord.id == outcome_id, PolicyAuditRecord.tenant_id == tenant_id
        )
    )
    return None if attempt is None else _with_owner(session, attempt)


def claim(session: Session, outcome: UnknownOutcome, *, operator_id: str) -> None:
    """Make this operator the owner, taking over from the previous one if there is one.

    Taking over is allowed so an outcome never waits for someone who is away.
    """

    row = _open_row(session, outcome, operator_id)
    if row.owner_actor_id != operator_id:
        row.owner_actor_id = operator_id
        row.claimed_at = utc_now_naive()
    session.commit()


def reconcile(
    session: Session, outcome: UnknownOutcome, *, operator_id: str, result: ReconciledResult
) -> None:
    """Record what the operator found, but only when the database can prove it."""

    row = _open_row(session, outcome, operator_id)
    if row.owner_actor_id != operator_id:
        raise OutcomeOwnedError
    proven = evidence(session, outcome)
    if result == "committed" and proven != "committed":
        raise OutcomeContradictedError("No receipt exists for this write.")
    if result == "not_committed" and proven == "committed":
        raise OutcomeContradictedError("A receipt exists: this write was committed.")
    if proven == "in_flight":
        raise OutcomeInFlightError
    row.result = result
    row.resolved_by_actor_id = operator_id
    row.resolved_at = utc_now_naive()
    session.commit()


def evidence(session: Session, outcome: UnknownOutcome) -> Evidence:
    """What the database proves about this write right now."""

    # Order matters: first establish that nothing can still commit, then read the receipt.
    settled = _attempt_has_settled(session, outcome.attempt)
    if _receipt_exists(session, outcome):
        return "committed"
    return "not_committed" if settled else "in_flight"


def _with_owner(session: Session, attempt: PolicyAuditRecord) -> UnknownOutcome:
    assert attempt.action_id is not None
    row = session.scalar(_reconciliation(attempt))
    return UnknownOutcome(
        attempt=attempt,
        idempotency_key=attempt.action_id,
        owner_actor_id=None if row is None else row.owner_actor_id,
    )


def _reconciliation(attempt: PolicyAuditRecord) -> Select[tuple[WriteOutcomeReconciliation]]:
    return select(WriteOutcomeReconciliation).where(
        WriteOutcomeReconciliation.tenant_id == attempt.tenant_id,
        WriteOutcomeReconciliation.actor_id == attempt.actor_id,
        WriteOutcomeReconciliation.operation == attempt.tool_name,
        WriteOutcomeReconciliation.idempotency_key == attempt.action_id,
    )


def _open_row(
    session: Session, outcome: UnknownOutcome, operator_id: str
) -> WriteOutcomeReconciliation:
    """Lock the unresolved row, creating it with this operator as owner when missing."""

    row = session.scalar(
        _reconciliation(outcome.attempt).with_for_update().execution_options(populate_existing=True)
    )
    if row is None:
        row = WriteOutcomeReconciliation(
            tenant_id=outcome.attempt.tenant_id,
            actor_id=outcome.attempt.actor_id,
            operation=outcome.attempt.tool_name,
            idempotency_key=outcome.idempotency_key,
            owner_actor_id=operator_id,
        )
        session.add(row)
        try:
            session.flush()
        except IntegrityError as error:
            raise OutcomeOwnedError from error
    if row.result is not None:
        raise OutcomeNotOpenError
    return row


def _receipt_exists(session: Session, outcome: UnknownOutcome) -> bool:
    return (
        session.scalar(
            select(BusinessActionReceipt.id).where(
                BusinessActionReceipt.tenant_id == outcome.attempt.tenant_id,
                BusinessActionReceipt.actor_id == outcome.attempt.actor_id,
                BusinessActionReceipt.operation == outcome.attempt.tool_name,
                BusinessActionReceipt.idempotency_key == outcome.idempotency_key,
            )
        )
        is not None
    )


def _attempt_has_settled(session: Session, attempt: PolicyAuditRecord) -> bool:
    """Whether the attempt's transaction can no longer commit.

    The statement timeout bounds each statement, lock waits included, but not a transaction
    left open between statements. So after the settle period PostgreSQL is also asked whether
    any transaction from that time is still open.
    """

    cutoff = attempt.created_at + settle_period()
    if utc_now_naive() <= cutoff:
        return False
    if session.get_bind().dialect.name != "postgresql":
        return True
    return not session.scalar(
        text(
            "SELECT EXISTS (SELECT 1 FROM pg_stat_activity"
            " WHERE datname = current_database() AND pid <> pg_backend_pid()"
            " AND backend_type = 'client backend' AND xact_start <= :cutoff)"
        ),
        {"cutoff": cutoff.replace(tzinfo=UTC)},
    )
