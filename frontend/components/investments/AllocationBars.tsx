import React from "react";

import { Money } from "@/components/ui/Money";
import { useMoney } from "@/hooks/useMoney";
import type { AllocationSlice } from "@/utils/investments";
import { CHART_PALETTE } from "@/utils/chartTheme";

/** Allocation as labelled bars: readable at any width, and every share is in the text. */
export function AllocationBars({ slices, label }: { slices: AllocationSlice[]; label: string }) {
  const { pct } = useMoney();
  if (slices.length === 0) {
    return <p className="text-sm text-ink-muted">Nothing valued yet.</p>;
  }
  return (
    <ul aria-label={label} className="space-y-3">
      {slices.map((slice, i) => (
        <li key={slice.key}>
          <div className="mb-1 flex items-baseline justify-between gap-3 text-sm">
            <span className="min-w-0 truncate font-medium text-ink">{slice.key}</span>
            <span className="shrink-0 text-ink-muted">
              <Money value={slice.valueCad} /> <span className="num ml-1 text-ink-subtle">{pct(slice.share * 100, 1)}</span>
            </span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-muted" aria-hidden="true">
            <div
              className="h-full rounded-full"
              style={{ width: `${Math.max(slice.share * 100, 0.5)}%`, background: CHART_PALETTE[i % CHART_PALETTE.length] }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}
