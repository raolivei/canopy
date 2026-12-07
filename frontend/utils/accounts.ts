/**
 * Shapes returned by `/v1/accounts` and the rules both account pages share.
 *
 * The rules (debt sign, balance dates, freshness, utilization) are defined in
 * docs/CALCULATION_CONTRACT.md, "Accounts and balances".
 */
import { format, isSameYear, parseISO } from "date-fns";

import { convertForView, type CurrencyView } from "@/hooks/useCurrencyView";

export type AccountKind = "checking" | "savings" | "cash" | "credit" | "loan" | "line_of_credit";
export type Freshness = "current" | "stale" | "unknown";

export interface Account {
  /** "asset:42" or "liability:7". */
  id: string;
  name: string;
  kind: AccountKind;
  /** Native currency. Positive for cash; for debts, the amount owed. */
  balance: number;
  currency: string;
  institution?: string | null;
  external_account_id?: string | null;
  last4?: string | null;
  source?: string | null;
  /** When Canopy last changed the balance (for imports, the import time). */
  updated_at?: string | null;
  /** The date the balance was true; null when unknown. */
  balance_as_of?: string | null;
  freshness?: Freshness;
  liability_type?: string | null;
  credit_limit?: number | null;
  available_credit?: number | null;
  /** Amount owed / limit: 0.25 = 25 %, above 1 when over the limit. */
  utilization?: number | null;
  /** 0.1999 = 19.99 %. */
  apr?: number | null;
  minimum_payment?: number | null;
  fixed_payment?: number | null;
  next_payment_due?: string | null;
  last_statement_balance?: number | null;
  last_statement_date?: string | null;
  original_principal?: number | null;
}

export interface CurrencyTotals {
  cash: number;
  debt: number;
  net: number;
}

export interface AccountsResponse {
  summary: { total_cash: number; total_debt: number; net_cash: number; currency: string };
  accounts: Account[];
  totals_by_currency: Record<"CAD" | "USD", CurrencyTotals>;
  totals_combined: Record<"CAD" | "USD", CurrencyTotals & { currency: string }>;
  fx: { usd_cad_rate: number | null; as_of_date: string | null; source: string | null; is_stale: boolean };
}

export interface BalancePoint {
  as_of: string;
  balance: number;
}

export interface AccountTransaction {
  id: number | null;
  description: string;
  amount: number;
  currency: string;
  type: "income" | "expense" | "transfer" | "buy" | "sell";
  category?: string | null;
  date: string;
  account?: string | null;
  merchant?: string | null;
}

export interface AccountDetail {
  account: Account;
  /** Oldest first, in the account's own currency. */
  history: BalancePoint[];
  /** Newest first. */
  recent_transactions: AccountTransaction[];
}

/** Matches `STALE_AFTER_DAYS` in backend/api/accounts.py. */
export const STALE_AFTER_DAYS = 45;

export const KIND_LABEL: Record<AccountKind, string> = {
  checking: "Chequing",
  savings: "Savings",
  cash: "Cash",
  credit: "Credit card",
  line_of_credit: "Line of credit",
  loan: "Loan",
};

const LIABILITY_TYPE_LABEL: Record<string, string> = {
  mortgage: "Mortgage",
  car_loan: "Car loan",
  personal_loan: "Personal loan",
  student_loan: "Student loan",
};

/** "Car loan" rather than "Loan" when the type is known. */
export function kindLabel(account: Pick<Account, "kind" | "liability_type">): string {
  return (account.liability_type && LIABILITY_TYPE_LABEL[account.liability_type]) || KIND_LABEL[account.kind];
}

/**
 * "Example Bank · •••• 8813 · Credit card". The last four digits are left out
 * when the account's name already shows them.
 */
export function accountMeta(
  account: Pick<Account, "name" | "institution" | "last4" | "kind" | "liability_type">,
  withKind: boolean,
): string {
  const last4 = account.last4 && !account.name.includes(account.last4) ? `•••• ${account.last4}` : null;
  return [account.institution, last4, withKind ? kindLabel(account) : null].filter(Boolean).join(" · ");
}

export function isDebt(kind: AccountKind): boolean {
  return kind === "credit" || kind === "line_of_credit" || kind === "loan";
}

/** `/accounts/liability/7` for `liability:7`. */
export function accountHref(account: Pick<Account, "id">): string {
  const [kind, id] = account.id.split(":");
  return `/accounts/${kind}/${id}`;
}

/** Single-currency views only count accounts in that currency; combined views count all. */
export function countsInView(account: Pick<Account, "currency">, view: CurrencyView): boolean {
  const currency = (account.currency || "CAD").toUpperCase();
  if (view === "CAD") return currency === "CAD";
  if (view === "USD") return currency === "USD";
  return true;
}

/** The view's cash / debt / net totals, as the API computed them. */
export function totalsForView(data: AccountsResponse, view: CurrencyView): CurrencyTotals {
  switch (view) {
    case "CAD":
      return data.totals_by_currency.CAD;
    case "USD":
      return data.totals_by_currency.USD;
    case "COMBINED_CAD":
      return data.totals_combined.CAD;
    case "COMBINED_USD":
      return data.totals_combined.USD;
  }
}

/** Sum of balances in the view's currency (accounts outside a single-currency view add 0). */
export function sumInView(accounts: Account[], view: CurrencyView, rate: number | null): number {
  return accounts.reduce((sum, a) => sum + convertForView(a.balance, a.currency, view, rate), 0);
}

/** Cash minus what is owed, in the view's currency. */
export function netInView(accounts: Account[], view: CurrencyView, rate: number | null): number {
  return accounts.reduce((sum, a) => {
    const value = convertForView(a.balance, a.currency, view, rate);
    return isDebt(a.kind) ? sum - value : sum + value;
  }, 0);
}

export interface CardUtilization {
  owed: number;
  limit: number;
  ratio: number;
  cards: number;
}

/**
 * Utilization across the credit cards that have a limit, inside the view.
 * Overpaid cards count as owing nothing; combined views convert balances and
 * limits with the same rate.
 */
export function cardUtilization(accounts: Account[], view: CurrencyView, rate: number | null): CardUtilization | null {
  let owed = 0;
  let limit = 0;
  let cards = 0;
  for (const a of accounts) {
    if (a.kind !== "credit" || !a.credit_limit || a.credit_limit <= 0 || !countsInView(a, view)) continue;
    owed += convertForView(Math.max(a.balance, 0), a.currency, view, rate);
    limit += convertForView(a.credit_limit, a.currency, view, rate);
    cards += 1;
  }
  return limit > 0 ? { owed, limit, ratio: owed / limit, cards } : null;
}

export type UtilizationLevel = "ok" | "high" | "full";

/** Above 30 % is high; at or past the limit is full. */
export function utilizationLevel(ratio: number): UtilizationLevel {
  if (ratio >= 1) return "full";
  if (ratio > 0.3) return "high";
  return "ok";
}

/** "19.99%". Rates are not amounts, so privacy mode leaves them visible. */
export function formatRate(rate: number): string {
  return `${(rate * 100).toFixed(2)}%`;
}

/**
 * "Nov 30", or "Nov 30, 2025" outside the current year. Reads only the
 * calendar date, so a row stored at midnight UTC is not shown a day early.
 */
export function formatAccountDate(iso: string, today: Date = new Date()): string {
  return shortDate(parseISO(iso.slice(0, 10)), today);
}

/**
 * A moment such as `updated_at`, shown as the local calendar date. The API
 * stores UTC, so a timestamp without a zone is read as UTC.
 */
export function formatAccountTimestamp(iso: string, today: Date = new Date()): string {
  const zoned = !iso.includes("T") || /([zZ]|[+-]\d{2}:?\d{2})$/.test(iso);
  return shortDate(parseISO(zoned ? iso : `${iso}Z`), today);
}

function shortDate(day: Date, today: Date): string {
  return isSameYear(day, today) ? format(day, "MMM d") : format(day, "MMM d, yyyy");
}

export interface AccountSection {
  key: string;
  title: string;
  description?: string;
  accounts: Account[];
  /** "total" sums the balances; "net" subtracts what is owed. */
  totalKind: "total" | "net";
}

const byName = (a: Account, b: Account) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" });

const TYPE_SECTIONS: { key: string; title: string; description: string; kinds: AccountKind[] }[] = [
  { key: "cash", title: "Cash", description: "Chequing, savings and cash", kinds: ["checking", "savings", "cash"] },
  {
    key: "credit",
    title: "Credit cards & lines of credit",
    description: "Amounts owed on revolving credit",
    kinds: ["credit", "line_of_credit"],
  },
  { key: "loans", title: "Loans", description: "Mortgages and car, student and personal loans", kinds: ["loan"] },
];

/** Cash, then cards and lines of credit, then loans. Empty sections are left out. */
export function groupByType(accounts: Account[]): AccountSection[] {
  return TYPE_SECTIONS.map(({ kinds, ...section }) => ({
    ...section,
    accounts: accounts.filter((a) => kinds.includes(a.kind)).sort(byName),
    totalKind: "total" as const,
  })).filter((section) => section.accounts.length > 0);
}

const OTHER_INSTITUTION = "Other institution";
const KIND_ORDER: AccountKind[] = ["checking", "savings", "cash", "credit", "line_of_credit", "loan"];

/** One section per institution (blank last), cash before debt inside each. */
export function groupByInstitution(accounts: Account[]): AccountSection[] {
  const groups = new Map<string, Account[]>();
  for (const a of accounts) {
    const key = a.institution?.trim() || OTHER_INSTITUTION;
    groups.set(key, [...(groups.get(key) ?? []), a]);
  }
  const rank = (name: string) => (name === OTHER_INSTITUTION ? "￿" : name.toLowerCase());
  return Array.from(groups.entries())
    .sort(([a], [b]) => rank(a).localeCompare(rank(b)))
    .map(([institution, rows]) => ({
      key: `institution:${institution}`,
      title: institution,
      accounts: [...rows].sort((a, b) => KIND_ORDER.indexOf(a.kind) - KIND_ORDER.indexOf(b.kind) || byName(a, b)),
      totalKind: "net" as const,
    }));
}
