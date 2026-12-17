import React, { useState } from "react";
import { AlertTriangle } from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { usePrivacyMode } from "@/hooks/usePrivacyMode";
import { Button } from "@/components/ui/Button";
import { api, describeApiError } from "@/lib/api";
import { flagLabel, isMissingCost, type LedgerFlag } from "@/utils/investments";

function CostFix({ eventId }: { eventId: number }) {
  const queryClient = useQueryClient();
  const [price, setPrice] = useState("");
  const save = useMutation({
    mutationFn: () => api.patch(`/v1/ledger/events/${eventId}`, { price: price.trim() }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["investments"] }),
  });
  const inputId = `cost-fix-${eventId}`;
  return (
    <form
      className="mt-2 flex flex-wrap items-end gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (price.trim()) save.mutate();
      }}
    >
      <label htmlFor={inputId} className="text-xs text-ink-muted">
        Cost per unit, in the event&apos;s currency
        <input
          id={inputId}
          inputMode="decimal"
          value={price}
          onChange={(e) => setPrice(e.target.value)}
          className="mt-1 block w-36 rounded-md border border-line bg-surface px-2 py-1.5 text-sm text-ink"
        />
      </label>
      <Button type="submit" size="sm" variant="secondary" loading={save.isPending} disabled={!price.trim()}>
        Save cost
      </Button>
      {save.isError && (
        <p role="alert" className="w-full text-xs text-negative">
          {describeApiError(save.error)}
        </p>
      )}
    </form>
  );
}

/**
 * What the ledger couldn't decide: missing costs (fixable here), unmatched
 * transfers, missing rates. Each flag's message comes from the engine.
 */
export function NeedsAttention({ flags }: { flags: LedgerFlag[] }) {
  const { privacyMode, hydrated } = usePrivacyMode();
  if (flags.length === 0) return null;
  return (
    <section aria-labelledby="needs-attention" className="rounded-lg border border-caution/40 bg-caution/5 p-4">
      <h2 id="needs-attention" className="flex items-center gap-2 text-base font-semibold text-ink">
        <AlertTriangle className="h-4 w-4 text-caution" aria-hidden="true" />
        Needs attention ({flags.length})
      </h2>
      <ul className="mt-3 divide-y divide-line">
        {flags.map((flag, i) => {
          const eventId = flag.event_ids.find((id): id is number => typeof id === "number");
          return (
            <li key={`${flag.code}-${flag.ticker}-${flag.account}-${i}`} className="py-3 first:pt-0 last:pb-0">
              <p className="text-sm font-medium text-ink">
                {flagLabel(flag.code)}
                {flag.ticker && <span className="text-ink-muted"> · {flag.ticker}</span>}
                {flag.account && <span className="text-ink-muted"> · {flag.account}</span>}
              </p>
              {hydrated && !privacyMode && <p className="text-sm text-ink-muted">{flag.message}</p>}
              {hydrated && !privacyMode && isMissingCost(flag) && eventId !== undefined && <CostFix eventId={eventId} />}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
