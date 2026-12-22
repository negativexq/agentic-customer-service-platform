import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { UnknownOutcome } from "./types";
import { OutcomeRow } from "./UnknownOutcomesPage";

const noop = () => {};
const row = (over: Partial<UnknownOutcome>) => renderToStaticMarkup(
  <ul><OutcomeRow busy={false} onClaim={noop} onRecord={noop} onOpenConversation={noop} onOpenRun={noop} outcome={{
    id: 1, operation: "cancel_order", idempotency_key: "act_1", customer_id: 1, customer_name: "Ada", conversation_id: "c", conversation_pk: 4, run_id: "run-1",
    evidence: "not_committed", first_seen_at: "2026-11-23T10:00:00", owner_actor_id: null, owned_by_me: false, ...over,
  }} /></ul>,
);

describe("unknown outcomes", () => {
  it("asks for an owner before a result can be recorded", () => {
    expect(row({})).toContain("Claim");
    expect(row({})).not.toContain("Record result");
    expect(row({ owner_actor_id: "someone" })).toContain("Take over");
    expect(row({ owner_actor_id: "me", owned_by_me: true })).toContain("Record result");
  });

  it("does not offer a result while the attempt may still finish", () => {
    const disabled = /<button[^>]*\sdisabled=""[^>]*>Record result/;
    expect(row({ owner_actor_id: "me", owned_by_me: true, evidence: "in_flight" })).toMatch(disabled);
    expect(row({ owner_actor_id: "me", owned_by_me: true, evidence: "committed" })).not.toMatch(disabled);
  });
});
