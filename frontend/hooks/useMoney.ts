/**
 * Currency + percent formatters that respect privacy mode.
 *
 * Prefer this over importing ``formatCurrency`` directly on any page
 * that shows balances the user might want to hide.
 */

import { useCallback } from "react";
import {
  formatCurrency as formatCurrencyRaw,
  formatCurrencyCompact as formatCurrencyCompactRaw,
  formatMoney,
  formatPercent,
  type FormatMoneyOptions,
} from "@/utils/currency";
import { usePrivacyMode } from "@/hooks/usePrivacyMode";

export function useMoney(): {
  fmt: (amount: number, currencyCode?: string) => string;
  fmtCompact: (amount: number, currencyCode?: string) => string;
  /** Full control (signed, compact, digits); still masked in privacy mode. */
  money: (amount: number, currencyCode?: string, opts?: Omit<FormatMoneyOptions, "private">) => string;
  pct: (value: number, fractionDigits?: number) => string;
  /** Signed percent ("+4.20%"), masked in privacy mode. */
  signedPct: (value: number, fractionDigits?: number) => string;
  privacyMode: boolean;
} {
  const { privacyMode } = usePrivacyMode();

  const fmt = useCallback(
    (amount: number, currencyCode?: string) =>
      formatCurrencyRaw(amount, currencyCode ?? "CAD", { private: privacyMode }),
    [privacyMode],
  );

  const fmtCompact = useCallback(
    (amount: number, currencyCode?: string) =>
      formatCurrencyCompactRaw(amount, currencyCode ?? "CAD", { private: privacyMode }),
    [privacyMode],
  );

  const money = useCallback(
    (amount: number, currencyCode?: string, opts?: Omit<FormatMoneyOptions, "private">) =>
      formatMoney(amount, currencyCode ?? "CAD", { ...opts, private: privacyMode }),
    [privacyMode],
  );

  const pct = useCallback(
    (value: number, fractionDigits = 2) => {
      if (privacyMode) {
        const width = Math.max(4, fractionDigits + 2);
        return `${"*".repeat(width)}%`;
      }
      if (!Number.isFinite(value)) return `${(0).toFixed(fractionDigits)}%`;
      return `${value.toFixed(fractionDigits)}%`;
    },
    [privacyMode],
  );

  const signedPct = useCallback(
    (value: number, fractionDigits = 2) => {
      if (privacyMode) return `${"*".repeat(Math.max(4, fractionDigits + 2))}%`;
      return formatPercent(value, { fractionDigits, signed: true });
    },
    [privacyMode],
  );

  return { fmt, fmtCompact, money, pct, signedPct, privacyMode };
}
