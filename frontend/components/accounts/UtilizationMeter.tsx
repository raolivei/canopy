import React from "react";

import { useMoney } from "@/hooks/useMoney";
import { utilizationLevel } from "@/utils/accounts";
import { cn } from "@/utils/cn";

const FILL = {
  ok: "bg-brand",
  high: "bg-caution",
  full: "bg-negative",
} as const;

interface UtilizationMeterProps {
  /** Amount owed / limit; may exceed 1. */
  ratio: number;
  /** Accessible name, e.g. "Example Visa credit used". */
  label: string;
  className?: string;
}

/**
 * How much of a credit limit is used. The bar stops at the limit; the
 * accessible text keeps the real figure. Hidden with amounts in privacy mode.
 */
export function UtilizationMeter({ ratio, label, className }: UtilizationMeterProps) {
  const { pct, privacyMode } = useMoney();
  const track = cn("h-1.5 w-full overflow-hidden rounded-full bg-muted", className);
  if (privacyMode) return <div className={track} aria-hidden="true" />;

  const percent = Math.max(ratio, 0) * 100;
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.min(Math.round(percent), 100)}
      aria-valuetext={`${pct(percent, 0)} of the limit used`}
      className={track}
    >
      <div
        className={cn("h-full rounded-full", FILL[utilizationLevel(ratio)])}
        style={{ width: `${Math.min(percent, 100)}%` }}
      />
    </div>
  );
}
