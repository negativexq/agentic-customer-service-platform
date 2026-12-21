import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { request } from "../../api/client";
import type { ReconciledResult, UnknownOutcome } from "./types";

const base = "/operator/unknown-outcomes";

export const outcomesApi = {
  list: () => request<UnknownOutcome[]>(base),
  claim: (id: number) => request<void>(`${base}/${id}/claim`, { method: "POST" }),
  reconcile: (id: number, result: ReconciledResult) => request<void>(`${base}/${id}/reconcile`, { method: "POST", body: JSON.stringify({ result }) }),
};

const queryKey = ["unknown-outcomes"] as const;

export const useUnknownOutcomes = () => useQuery({ queryKey, queryFn: outcomesApi.list, refetchInterval: 30_000 });

/** Refreshes after failures too: a refusal means the list on screen is out of date. */
export function useOutcomeMutation<TInput>(fn: (input: TInput) => Promise<void>) {
  const client = useQueryClient();
  return useMutation({ mutationFn: fn, onSettled: () => client.invalidateQueries({ queryKey }) });
}
