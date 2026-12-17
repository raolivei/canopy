import React from "react";

import { usePrivacyMode } from "@/hooks/usePrivacyMode";
import { cn } from "@/utils/cn";

const formatter = new Intl.NumberFormat("en-CA", { maximumFractionDigits: 8 });

/** Units held: up to 8 decimals (crypto), masked in privacy mode like amounts. */
export function Quantity({ value, className }: { value: number | null | undefined; className?: string }) {
  const { privacyMode } = usePrivacyMode();
  if (value == null || !Number.isFinite(value)) return <span className={cn("num text-ink-subtle", className)}>—</span>;
  return <span className={cn("num", className)}>{privacyMode ? "****" : formatter.format(value)}</span>;
}
