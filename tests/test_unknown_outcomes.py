from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.agent.llm.fake import FakeDecisionProvider
from app.agent.runtime import AgentRuntime
from app.agent.schemas import AgentRequestType, Intent, StructuredDecision
from app.agent.tool_catalog import TOOL_DEFINITIONS, AgentToolDefinition
from app.core.context import ExecutionContext
from app.core.time import utc_now_naive
from app.models import BusinessActionReceipt, Customer, PolicyAuditRecord
from app.models.entities import WriteOutcomeReconciliation
from app.observability.metrics import UnknownOutcomeSummary
from app.policies.repository import SqlAlchemyPolicyAuditRepository
from app.resilience.errors import UnknownWriteOutcomeError
from app.services.idempotency import IdempotencyScope
from app.services.unknown_outcomes import (
    OutcomeInFlightError,
    OutcomeOwnedError,
    build_summary_reader,
    claim,
    get_open,
    list_open,
    reconcile,
    settle_period,
    summarize_open,
)
from tests.test_refund_postgres_concurrency import pg_engine  # noqa: F401

CUSTOMER_ONE = {"Authorization": "Bearer test-customer-one-token"}


def _add_event(
    session: Session,
    status: str,
    *,
    key: str = "act_1",
    age: timedelta = timedelta(hours=1),
    tenant: str = "default",
) -> PolicyAuditRecord:
    record = PolicyAuditRecord(
        tenant_id=tenant,
        event_id=f"{tenant}-{key}-{status}",
        agent_run_id=f"run-{key}",
        request_id="request",
        conversation_id="conversation",
        actor_id="customer-1",
        actor_type="customer",
        roles=[],
        effective_customer_id=1,
        action_id=key,
        tool_name="cancel_order",
        risk_level=2,
        policy_outcome="allow",
        reason_codes=[],
        timestamp=utc_now_naive() - age,
        stage="execution",
        execution_status=status,
        created_at=utc_now_naive() - age,
    )
    session.add(record)
    session.commit()
    return record


def _add_unknown(
    session: Session, key: str = "act_1", age: timedelta = timedelta(hours=1)
) -> PolicyAuditRecord:
    attempt = _add_event(session, "attempted", key=key, age=age)
    _add_event(session, "unknown", key=key, age=age)
    return attempt


def _add_receipt(session: Session, key: str = "act_1") -> None:
    session.add(
        BusinessActionReceipt(
            actor_id="customer-1",
            operation="cancel_order",
            idempotency_key=key,
            request_fingerprint="f" * 64,
            customer_id=1,
            result_id=3,
        )
    )
    session.commit()


def _url(attempt: PolicyAuditRecord, action: str) -> str:
    return f"/operator/unknown-outcomes/{attempt.id}/{action}"


def test_unresolved_outcome_ages_in_the_summary_until_it_is_reconciled(
    client: TestClient, db_session: Session
) -> None:
    attempt = _add_unknown(db_session)
    summary = summarize_open(db_session)
    assert summary.unresolved == 1
    assert summary.oldest_age_seconds == pytest.approx(3600, abs=60)

    (entry,) = client.get("/operator/unknown-outcomes").json()
    assert (entry["operation"], entry["idempotency_key"]) == ("cancel_order", "act_1")
    assert entry["owner_actor_id"] is None
    assert (entry["customer_name"], entry["run_id"]) == ("Test Customer", "run-act_1")
    assert entry["conversation_pk"] is None

    assert client.post(_url(attempt, "claim")).status_code == 204
    assert client.get("/operator/unknown-outcomes").json()[0]["owned_by_me"] is True

    response = client.post(_url(attempt, "reconcile"), json={"result": "not_committed"})
    assert response.status_code == 204, response.text
    assert client.get("/operator/unknown-outcomes").json() == []
    assert summarize_open(db_session) == UnknownOutcomeSummary(0, 0.0)
    row = db_session.scalars(select(WriteOutcomeReconciliation)).one()
    assert (row.result, row.owner_actor_id, row.resolved_by_actor_id) == (
        "not_committed",
        "operator-test",
        "operator-test",
    )
    assert row.resolved_at is not None
    assert client.post(_url(attempt, "claim")).status_code == 404


def test_only_writes_without_a_proven_end_are_open(db_session: Session) -> None:
    for end in ("success", "failure"):
        _add_event(db_session, "attempted", key=end)
        _add_event(db_session, end, key=end)
    _add_event(db_session, "attempted", key="running", age=timedelta(seconds=1))
    _add_event(db_session, "attempted", key="crashed")

    opened = list_open(db_session, tenant_id="default", customer_ids=None, limit=10)
    assert [outcome.idempotency_key for outcome in opened] == ["crashed"]
    assert list_open(db_session, tenant_id="other", customer_ids=None, limit=10) == []
    assert list_open(db_session, tenant_id="default", customer_ids=[2], limit=10) == []


def test_receipt_decides_what_may_be_recorded(client: TestClient, db_session: Session) -> None:
    lost = _add_unknown(db_session, "act_lost")
    kept = _add_unknown(db_session, "act_kept")
    _add_receipt(db_session, "act_kept")

    entries = client.get("/operator/unknown-outcomes").json()
    assert {entry["idempotency_key"]: entry["evidence"] for entry in entries} == {
        "act_lost": "not_committed",
        "act_kept": "committed",
    }
    for attempt, wrong, right in (
        (lost, "committed", "not_committed"),
        (kept, "not_committed", "committed"),
    ):
        url = _url(attempt, "reconcile")
        assert client.post(url, json={"result": wrong}).status_code == 409
        assert client.post(url, json={"result": right}).status_code == 204


def test_missing_receipt_proves_nothing_while_the_attempt_may_commit(
    client: TestClient, db_session: Session
) -> None:
    attempt = _add_unknown(db_session, age=timedelta(seconds=1))
    url = _url(attempt, "reconcile")
    assert client.get("/operator/unknown-outcomes").json()[0]["evidence"] == "in_flight"
    assert client.post(url, json={"result": "not_committed"}).status_code == 409
    assert summarize_open(db_session).unresolved == 1
    # The late commit arrives: its receipt is proof at once.
    _add_receipt(db_session)
    assert client.post(url, json={"result": "committed"}).status_code == 204


def test_only_the_owner_reconciles_and_ownership_can_be_taken_over(db_session: Session) -> None:
    attempt = _add_unknown(db_session)
    outcome = get_open(db_session, tenant_id="default", outcome_id=attempt.id)
    assert outcome is not None
    claim(db_session, outcome, operator_id="first")
    with pytest.raises(OutcomeOwnedError):
        reconcile(db_session, outcome, operator_id="second", result="not_committed")
    db_session.rollback()
    claim(db_session, outcome, operator_id="second")
    reconcile(db_session, outcome, operator_id="second", result="not_committed")
    assert summarize_open(db_session).unresolved == 0


def test_customers_cannot_see_or_reconcile(client: TestClient, db_session: Session) -> None:
    attempt = _add_unknown(db_session)
    assert client.get("/operator/unknown-outcomes", headers=CUSTOMER_ONE).status_code == 403
    response = client.post(
        _url(attempt, "reconcile"), json={"result": "not_committed"}, headers=CUSTOMER_ONE
    )
    assert response.status_code == 403


def test_agent_run_with_unknown_outcome_is_listed(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unknown(
        session: Session,
        context: ExecutionContext,
        request: BaseModel,
        idempotency: IdempotencyScope | None,
    ) -> object:
        raise UnknownWriteOutcomeError("create_support_ticket")

    original = TOOL_DEFINITIONS["create_support_ticket"]
    monkeypatch.setitem(
        TOOL_DEFINITIONS,
        "create_support_ticket",
        AgentToolDefinition(original.input_model, unknown),
    )
    runtime = AgentRuntime(
        provider=FakeDecisionProvider(
            [
                StructuredDecision(
                    intent=Intent.TICKET_CREATE,
                    request_type=AgentRequestType.WRITE_ACTION,
                    tool_name="create_support_ticket",
                    arguments={
                        "customer_id": 1,
                        "order_id": 3,
                        "category": "delivery",
                        "description": "late",
                    },
                    reason="unknown outcome test",
                )
            ]
        ),
        audit_log=SqlAlchemyPolicyAuditRepository(db_session),
    )
    result = runtime.run(
        conversation_id="unknown", customer_id=1, message="Create a ticket.", session=db_session
    )
    assert result.write_outcome_unknown is True
    (outcome,) = list_open(db_session, tenant_id="default", customer_ids=None, limit=10)
    assert outcome.attempt.tool_name == "create_support_ticket"
    # Audit time is stored as UTC whatever the host's time zone is.
    assert abs(utc_now_naive() - outcome.attempt.created_at) < timedelta(minutes=1)


def test_postgres_open_transaction_blocks_not_committed(
    pg_engine: object,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy.engine import Engine

    assert isinstance(pg_engine, Engine)
    monkeypatch.setattr("app.services.unknown_outcomes._SETTLE_MARGIN_SECONDS", -9.0)
    factory = sessionmaker(bind=pg_engine)
    with factory() as session, factory() as writer:
        attempt = _add_unknown(session, age=timedelta(0))
        # An uncommitted write that is idle, so no statement timeout can end it.
        writer.execute(update(Customer).where(Customer.id == 1).values(name="In flight"))
        session.execute(
            update(PolicyAuditRecord).values(
                created_at=datetime.now(UTC).replace(tzinfo=None)
                - settle_period()
                + timedelta(milliseconds=50)
            )
        )
        session.commit()
        session.refresh(attempt)
        assert build_summary_reader(factory)().unresolved == 1
        outcome = get_open(session, tenant_id="default", outcome_id=attempt.id)
        assert outcome is not None

        def record() -> None:
            reconcile(session, outcome, operator_id="operator", result="not_committed")

        _wait_until_settled(attempt.created_at)
        with pytest.raises(OutcomeInFlightError):
            record()
        session.rollback()
        writer.rollback()
        _eventually(record, session)
        assert build_summary_reader(factory)().unresolved == 0


def _wait_until_settled(created_at: datetime) -> None:
    from time import sleep

    while utc_now_naive() <= created_at + settle_period():
        sleep(0.02)


def _eventually(action: Callable[[], None], session: Session) -> None:
    """Other clients of a shared test server may briefly hold an older transaction."""

    from time import monotonic, sleep

    deadline = monotonic() + 10
    while True:
        try:
            action()
            return
        except OutcomeInFlightError:
            session.rollback()
            if monotonic() > deadline:
                raise
            sleep(0.2)
