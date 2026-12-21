/** Mirrors app/ui/unknown_outcome_schemas.py. */
export type ReconciledResult = "committed" | "not_committed";

export type UnknownOutcome = {
  id: number;
  operation: string;
  idempotency_key: string;
  customer_id: number;
  customer_name: string;
  conversation_id: string;
  conversation_pk: number | null;
  run_id: string;
  evidence: ReconciledResult | "in_flight";
  first_seen_at: string;
  owner_actor_id: string | null;
  owned_by_me: boolean;
};
