import React from "react";

import { cn } from "@/utils/cn";

export interface PageHeroProps {
  /** Small label above the figure, e.g. "Net worth". */
  label: string;
  /** The headline figure, usually a <Money>. */
  value: React.ReactNode;
  /** Change line under the figure (a <Delta>, period, comparison). */
  delta?: React.ReactNode;
  /** Context: as-of date, data freshness, what is included. */
  hint?: React.ReactNode;
  /** Controls on the right (period selector, currency view, actions). */
  actions?: React.ReactNode;
  /** Optional content under the figure, e.g. a chart. */
  children?: React.ReactNode;
  className?: string;
}

/** The page's headline number, shared by Overview, Investments and Insights. */
export function PageHero({ label, value, delta, hint, actions, children, className }: PageHeroProps) {
  return (
    <section className={cn("rounded-xl border border-line bg-surface p-5 sm:p-6", className)}>
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <p className="text-sm font-medium text-ink-muted">{label}</p>
          <div className="mt-1 text-4xl font-semibold tracking-tight text-ink sm:text-5xl">{value}</div>
          {(delta || hint) && (
            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-ink-muted">
              {delta}
              {hint && <span className="text-ink-subtle">{hint}</span>}
            </div>
          )}
        </div>
        {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children && <div className="mt-6">{children}</div>}
    </section>
  );
}
