import React from "react";
import { ArrowDownRight, ArrowUpRight } from "lucide-react";

import { toNumber } from "@/lib/api";
import { useMoney } from "@/hooks/useMoney";
import { cn } from "@/utils/cn";

type Tone = "auto" | "none" | "positive" | "negative";

function toneClass(tone: Tone, value: number): string {
  if (tone === "none") return "";
  if (tone === "positive") return "text-positive";
  if (tone === "negative") return "text-negative";
  if (value > 0) return "text-positive";
  if (value < 0) return "text-negative";
  return "";
}

export interface MoneyProps {
  /** Number, Decimal string from the API, or null for "no data". */
  value: number | string | null | undefined;
  currency?: string;
  compact?: boolean;
  /** Show "+" on positive values. */
  signed?: boolean;
  /** Colour by sign ("auto"), force a tone, or none (default). */
  tone?: Tone;
  /** Shown when the value is missing. Never rendered as 0. */
  placeholder?: string;
  className?: string;
}

/**
 * A money amount: tabular figures, privacy-masked, and "—" (not $0.00) when
 * the value is missing.
 */
export function Money({
  value,
  currency = "CAD",
  compact = false,
  signed = false,
  tone = "none",
  placeholder = "—",
  className,
}: MoneyProps) {
  const { money, privacyMode } = useMoney();
  const n = toNumber(value);
  if (n === null) {
    return <span className={cn("num text-ink-subtle", className)}>{placeholder}</span>;
  }
  return (
    <span className={cn("num", !privacyMode && toneClass(tone, n), className)}>
      {money(n, currency, { compact, signed })}
    </span>
  );
}

export interface DeltaProps {
  /** Percent change (12.5 means +12.5%). */
  percent?: number | string | null;
  /** Absolute change in money. */
  amount?: number | string | null;
  currency?: string;
  /** Some deltas are bad when positive (debt, spending). */
  invert?: boolean;
  className?: string;
}

/** A change indicator: arrow, signed amount and/or percent, coloured by direction. */
export function Delta({ percent, amount, currency = "CAD", invert = false, className }: DeltaProps) {
  const { money, signedPct, privacyMode } = useMoney();
  const pct = toNumber(percent);
  const amt = toNumber(amount);
  const direction = amt ?? pct;
  if (direction === null) return null;

  const good = invert ? direction < 0 : direction > 0;
  const bad = invert ? direction > 0 : direction < 0;
  const Arrow = direction >= 0 ? ArrowUpRight : ArrowDownRight;
  const label = direction > 0 ? "up" : direction < 0 ? "down" : "unchanged";

  return (
    <span
      className={cn(
        "num inline-flex items-center gap-0.5 text-sm font-medium",
        !privacyMode && good && "text-positive",
        !privacyMode && bad && "text-negative",
        (privacyMode || direction === 0) && "text-ink-muted",
        className,
      )}
    >
      <Arrow className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span className="sr-only">{label}</span>
      {amt !== null && <span>{money(amt, currency, { signed: true })}</span>}
      {amt !== null && pct !== null && <span className="text-ink-subtle">·</span>}
      {pct !== null && <span>{signedPct(pct)}</span>}
    </span>
  );
}
