import React from "react";
import Link from "next/link";

import { cn } from "@/utils/cn";

export interface MetricCardProps {
  label: string;
  /** Usually a <Money>; any node is accepted (counts, percents, "—"). */
  value: React.ReactNode;
  /** A <Delta> or short comparison line. */
  delta?: React.ReactNode;
  /** One line of context: as-of date, source, what is included. */
  hint?: React.ReactNode;
  icon?: React.ComponentType<{ className?: string }>;
  /** Makes the whole card a drill-through link. */
  href?: string;
  className?: string;
}

/**
 * One headline figure with its label, change and context.
 *
 * The label is immediately followed by the value in the DOM (the icon is
 * positioned, not in the flow), so screen readers announce "Income, $1,000"
 * and tests can read a figure as `getByText(label).nextSibling`.
 */
export function MetricCard({ label, value, delta, hint, icon: Icon, href, className }: MetricCardProps) {
  const body = (
    <>
      {Icon && (
        <Icon className="absolute right-4 top-4 h-4 w-4 text-ink-subtle sm:right-5 sm:top-5" aria-hidden="true" />
      )}
      <p className={cn("text-xs font-medium uppercase tracking-wide text-ink-subtle", Icon && "pr-6")}>{label}</p>
      <div className="mt-2 text-base font-semibold tracking-tight text-ink min-[420px]:text-lg sm:text-2xl">{value}</div>
      {(delta || hint) && (
        <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-ink-muted">
          {delta}
          {hint && <span className="text-ink-subtle">{hint}</span>}
        </div>
      )}
    </>
  );

  const base = "relative block rounded-lg border border-line bg-surface p-4 [overflow-wrap:anywhere] sm:p-5";
  if (href) {
    return (
      <Link
        href={href}
        className={cn(base, "transition-colors hover:border-line-strong hover:bg-muted/40", className)}
      >
        {body}
      </Link>
    );
  }
  return <div className={cn(base, className)}>{body}</div>;
}
