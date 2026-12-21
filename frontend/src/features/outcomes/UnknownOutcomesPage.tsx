import { useState } from "react";
import { Button } from "@/components/primitives/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/primitives/dialog";
import { Skeleton } from "@/components/primitives/skeleton";
import { PageHeader } from "../../components/layout/PageHeader";
import { EmptyNote, Section } from "../improve/shared";
import { formatRelative, humanize, toneDot, type Tone } from "../runs/runPresentation";
import { outcomesApi, useOutcomeMutation, useUnknownOutcomes } from "./queries";
import type { ReconciledResult, UnknownOutcome } from "./types";

const evidenceText: Record<UnknownOutcome["evidence"], { label: string; detail: string; tone: Tone }> = {
  committed: { label: "It went through", detail: "The database holds a receipt for it.", tone: "success" },
  not_committed: { label: "It did not go through", detail: "There is no receipt, and the attempt can no longer finish.", tone: "warning" },
  in_flight: { label: "Too early to tell", detail: "There is no receipt yet, but the attempt may still finish.", tone: "neutral" },
};

const linkClass = "-mx-1 inline-flex min-h-7 items-center rounded px-1 text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring/40 focus-visible:outline-none";

export function OutcomeRow({ outcome, busy, onClaim, onRecord, onOpenConversation, onOpenRun }: {
  outcome: UnknownOutcome;
  busy: boolean;
  onClaim: () => void;
  onRecord: () => void;
  onOpenConversation: (pk: number) => void;
  onOpenRun: (runId: string) => void;
}) {
  const evidence = evidenceText[outcome.evidence];
  const pk = outcome.conversation_pk;
  return (
    <li className="grid items-center gap-x-6 gap-y-3 px-4 py-3 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_9rem]">
      <div className="grid min-w-0 gap-0.5">
        <p className="text-sm font-medium text-foreground">{humanize(outcome.operation)}</p>
        <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
          {pk === null ? <span>{outcome.customer_name}</span> : <button type="button" onClick={() => onOpenConversation(pk)} className={linkClass} aria-label={`Open ${outcome.customer_name}'s conversation`}>{outcome.customer_name}</button>}
          <span>{formatRelative(outcome.first_seen_at)}</span>
          <button type="button" onClick={() => onOpenRun(outcome.run_id)} className={`${linkClass} font-mono`} aria-label="Open the run">{outcome.run_id.slice(0, 12)}</button>
        </p>
      </div>
      <div className="min-w-0">
        <p className="flex items-center gap-2 text-sm"><span className={`size-1.5 shrink-0 rounded-full ${toneDot[evidence.tone]}`} aria-hidden="true" />{evidence.label}</p>
        <p className="pl-3.5 text-xs leading-5 text-muted-foreground">{evidence.detail}</p>
      </div>
      <div className="flex min-w-0 items-center justify-between gap-3 md:flex-col md:items-end md:gap-1">
        {outcome.owned_by_me
          ? <Button size="sm" disabled={busy || outcome.evidence === "in_flight"} onClick={onRecord}>Record result</Button>
          : <Button variant="outline" size="sm" disabled={busy} onClick={onClaim}>{outcome.owner_actor_id ? "Take over" : "Claim"}</Button>}
        <p className="max-w-full truncate text-xs text-muted-foreground" title={outcome.owner_actor_id ?? undefined}>{outcome.owned_by_me ? "Owned by you" : outcome.owner_actor_id ? `Owned by ${outcome.owner_actor_id}` : "No owner yet"}</p>
      </div>
    </li>
  );
}

export function UnknownOutcomesPage({ onOpenConversation, onOpenRun }: { onOpenConversation: (pk: number) => void; onOpenRun: (runId: string) => void }) {
  const query = useUnknownOutcomes();
  const claim = useOutcomeMutation(outcomesApi.claim);
  const reconcile = useOutcomeMutation((input: { id: number; result: ReconciledResult }) => outcomesApi.reconcile(input.id, input.result));
  // The result shown when the dialog opened is the one recorded, even if the list refreshes behind it.
  const [recording, setRecording] = useState<{ outcome: UnknownOutcome; result: ReconciledResult } | null>(null);
  // Kept apart from the entry so the text does not change while the dialog closes.
  const [dialogOpen, setDialogOpen] = useState(false);
  const busy = claim.isPending || reconcile.isPending;
  const failure = claim.error ?? reconcile.error;

  const record = async () => {
    if (!recording) return;
    // A refusal is shown above the list.
    await reconcile.mutateAsync({ id: recording.outcome.id, result: recording.result }).catch(() => undefined);
    setDialogOpen(false);
  };

  return (
    <div className="min-w-0">
      <PageHeader title="Unknown outcomes" description="Actions the assistant started without learning whether they went through. Claim one, check what the database shows, and record the result. Nothing here runs the action again." />
      <div className="grid gap-4 p-4 sm:p-6">
        {query.isError && <p role="alert" className="rounded-lg border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger">The list of unknown outcomes is unavailable.</p>}
        {failure && <p role="alert" className="rounded-lg border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger">{failure.message}</p>}
        <Section title="Waiting for a result" description="Oldest first">
          {!query.data ? (query.isError ? <EmptyNote>Nothing to show.</EmptyNote> : <Skeleton className="m-4 h-40" />) : query.data.length === 0 ? <EmptyNote>Every action has a known result.</EmptyNote> : (
            <ul className="divide-y divide-border">
                {query.data.map((outcome) => (
                  <OutcomeRow key={outcome.id} outcome={outcome} busy={busy} onOpenConversation={onOpenConversation} onOpenRun={onOpenRun}
                    onClaim={() => { reconcile.reset(); claim.mutate(outcome.id); }}
                    onRecord={() => { claim.reset(); reconcile.reset(); if (outcome.evidence !== "in_flight") { setRecording({ outcome, result: outcome.evidence }); setDialogOpen(true); } }} />
                ))}
            </ul>
          )}
        </Section>
      </div>
      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{recording?.result === "committed" ? "Record that it went through?" : "Record that it did not go through?"}</DialogTitle>
            <DialogDescription>
              {recording && <>{humanize(recording.outcome.operation)} for {recording.outcome.customer_name}. {evidenceText[recording.result].detail} This closes the entry and cannot be undone. The customer is not told automatically{recording.result === "not_committed" ? "; they can ask for the action again" : ""}.</>}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDialogOpen(false)}>Cancel</Button>
            <Button disabled={busy} onClick={() => { void record(); }}>Record result</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
