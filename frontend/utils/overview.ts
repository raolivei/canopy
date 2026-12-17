/**
 * Pure helpers for the Overview page. Net worth comes from the canonical
 * timeline (`/v1/networth/timeline`, docs/CALCULATION_CONTRACT.md "Net worth
 * over time"); cards from `/v1/accounts/`; holdings from the trade ledger.
 */

import type { Account } from "@/utils/accounts";
import type { Position, TimelinePoint } from "@/utils/investments";

export interface Change {
  amount: number;
  /** Percent points (12.5 = 12.5 %); null when the earlier value is 0 or below. */
  pct: number | null;
  from: string;
}

/** Latest net worth against the point `back` points earlier (month ends: 1 = last month). */
export function changeSince(points: TimelinePoint[], back: number): Change | null {
  if (points.length <= back) return null;
  const last = points[points.length - 1];
  const earlier = points[points.length - 1 - back];
  if (!last.complete || !earlier.complete) return null;
  const amount = last.net_worth - earlier.net_worth;
  return { amount, pct: earlier.net_worth > 0 ? (amount / earlier.net_worth) * 100 : null, from: earlier.date };
}

/** Why the latest point isn't complete, in words; empty when it is. */
export function incompleteReasons(point: TimelinePoint | undefined, staleAfterDays: number): string[] {
  if (!point) return [];
  const reasons: string[] = [];
  if (point.unpriced.length) reasons.push(`${point.unpriced.join(", ")} not priced`);
  const currencies = Object.keys(point.unconverted);
  if (currencies.length) reasons.push(`no CAD rate for ${currencies.join(", ")}`);
  if (point.stale_accounts) {
    reasons.push(
      `${point.stale_accounts} balance${point.stale_accounts === 1 ? "" : "s"} older than ${staleAfterDays} days`,
    );
  }
  return reasons;
}

/** Cards and lines of credit with a payment coming, soonest first; then the rest by utilization. */
export function upcomingPayments(accounts: Account[], today: string, limit = 5): Account[] {
  const credit = accounts.filter((a) => a.kind === "credit" || a.kind === "line_of_credit");
  const due = credit
    .filter((a) => a.next_payment_due && a.next_payment_due >= today)
    .sort((a, b) => String(a.next_payment_due).localeCompare(String(b.next_payment_due)));
  const rest = credit
    .filter((a) => !due.includes(a) && a.balance > 0)
    .sort((a, b) => (b.utilization ?? 0) - (a.utilization ?? 0));
  return [...due, ...rest].slice(0, limit);
}

export interface TopHolding {
  ticker: string;
  name: string | null;
  valueCad: number;
  gainCad: number | null;
  accounts: number;
}

/** Holdings by security across accounts, largest CAD value first. Unvalued holdings are left out. */
export function topHoldings(positions: Position[], limit = 5): TopHolding[] {
  const byTicker = new Map<string, TopHolding>();
  for (const p of positions) {
    if (p.market_value_cad == null) continue;
    const found = byTicker.get(p.ticker);
    if (found) {
      found.valueCad += p.market_value_cad;
      found.gainCad = found.gainCad == null || p.unrealized_gain_cad == null ? null : found.gainCad + p.unrealized_gain_cad;
      found.accounts += 1;
    } else {
      byTicker.set(p.ticker, {
        ticker: p.ticker,
        name: p.name,
        valueCad: p.market_value_cad,
        gainCad: p.unrealized_gain_cad,
        accounts: 1,
      });
    }
  }
  return Array.from(byTicker.values())
    .sort((a, b) => b.valueCad - a.valueCad)
    .slice(0, limit);
}

export interface Freshness {
  current: number;
  stale: number;
  /** The oldest price date among valued holdings. */
  oldestPrice: string | null;
}

export function freshness(accounts: Account[], positions: Position[]): Freshness {
  const prices = positions.map((p) => p.price_as_of).filter((d): d is string => Boolean(d)).sort();
  return {
    current: accounts.filter((a) => a.freshness === "current").length,
    stale: accounts.filter((a) => a.freshness === "stale").length,
    oldestPrice: prices[0] ?? null,
  };
}
