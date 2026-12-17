/**
 * Types and pure helpers for the Investments workspace.
 *
 * Every figure comes from the trade ledger endpoints (`/v1/portfolio/positions`,
 * `/realized`, `/income`, `/v1/ledger/*`) and the net-worth timeline. Nothing
 * here guesses: an unknown price, cost or rate stays `null` and is shown as
 * "—", never as 0.
 */

export type CostView = "account" | "tax";

export interface Position {
  ticker: string;
  name: string | null;
  asset_type: string | null;
  currency: string;
  account: string | null;
  broker: string | null;
  account_type: string | null;
  registered: boolean | null;
  quantity: number;
  average_cost: number | null;
  cost: number | null;
  average_cost_cad: number | null;
  cost_cad: number | null;
  price: number | null;
  price_as_of: string | null;
  market_value: number | null;
  market_value_cad: number | null;
  unrealized_gain: number | null;
  unrealized_gain_cad: number | null;
  unrealized_pct: number | null;
  weight: number | null;
  first_acquired: string | null;
  flags: string[];
}

export interface LedgerFlag {
  code: string;
  message: string;
  account: string | null;
  ticker: string | null;
  event_ids: (number | string)[];
}

export interface FxRateUsed {
  currency: string;
  rate: number;
  as_of: string;
}

export interface PositionsResponse {
  view: CostView;
  as_of: string;
  source: string;
  totals: {
    market_value_cad: number;
    cost_cad: number;
    unrealized_gain_cad: number | null;
    unrealized_pct: number | null;
    complete: boolean;
  };
  positions: Position[];
  fx_rates: FxRateUsed[];
  flags: LedgerFlag[];
}

export interface RealizedRow {
  date: string;
  tax_year: number | null;
  account: string | null;
  ticker: string;
  quantity: number;
  currency: string;
  proceeds: number | null;
  cost: number | null;
  gain: number | null;
  proceeds_cad: number | null;
  cost_cad: number | null;
  gain_cad: number | null;
  kind: string;
  loss_denied: boolean;
}

export interface RealizedResponse {
  view: CostView;
  year: number | null;
  gains_cad_by_year: Record<string, number | null>;
  realized: RealizedRow[];
}

export interface IncomeRow {
  date: string;
  account: string;
  ticker: string | null;
  currency: string;
  amount: number;
  amount_cad: number | null;
}

export interface IncomeResponse {
  year: number | null;
  total_cad: number;
  complete: boolean;
  dividends: IncomeRow[];
}

export interface TradeEvent {
  id: number;
  date: string;
  settlement_date: string | null;
  type: string;
  account: string | null;
  ticker: string | null;
  quantity: number | null;
  price: number | null;
  amount: number | null;
  currency: string;
  fees: number;
  fx_rate_to_cad: number | null;
  transfer_id: string | null;
  source: string;
  import_batch_id: string | null;
  notes: string | null;
}

export interface InvestmentAccount {
  id: number;
  label: string;
  broker: string;
  account_type: string;
  registered: boolean;
  events: number;
}

export interface ImportRow {
  line: number;
  status: "new" | "duplicate" | "error";
  date: string | null;
  type: string | null;
  account: string | null;
  ticker: string | null;
  errors: string[];
  warnings: string[];
}

export interface ImportReport {
  filename: string | null;
  committed: boolean;
  batch_id: string | null;
  rows_total: number;
  rows_new: number;
  rows_duplicate: number;
  rows_error: number;
  file_errors: string[];
  file_warnings: string[];
  accounts_to_create: string[];
  assets_to_create: string[];
  rows: ImportRow[];
}

export interface TimelinePoint {
  date: string;
  net_worth: number;
  investments: number;
  holdings: number;
  cash: number;
  debt: number;
  complete: boolean;
  unpriced: string[];
  unconverted: Record<string, number>;
  stale_accounts: number;
}

export interface TimelineResponse {
  currency: string;
  stale_after_days: number;
  points: TimelinePoint[];
}

// ---------------------------------------------------------------------------
// Labels
// ---------------------------------------------------------------------------

export const EVENT_TYPES = [
  "BUY",
  "SELL",
  "DIV",
  "FEE",
  "TRANSFER_IN",
  "TRANSFER_OUT",
  "SPLIT",
  "DEPOSIT",
  "WITHDRAW",
] as const;

export const ACCOUNT_TYPES = ["tfsa", "rrsp", "fhsa", "resp", "rrif", "lira", "non_registered"] as const;

const ACCOUNT_TYPE_LABELS: Record<string, string> = {
  tfsa: "TFSA",
  rrsp: "RRSP",
  fhsa: "FHSA",
  resp: "RESP",
  rrif: "RRIF",
  lira: "LIRA",
  non_registered: "Non-registered",
};

export function accountTypeLabel(type: string | null | undefined): string {
  if (!type) return "—";
  return ACCOUNT_TYPE_LABELS[type] ?? type;
}

const ASSET_TYPE_LABELS: Record<string, string> = {
  stock: "Stocks",
  etf: "ETFs",
  crypto: "Crypto",
  bond: "Bonds",
};

export function assetClassLabel(type: string | null | undefined): string {
  if (!type) return "Other";
  return ASSET_TYPE_LABELS[type.toLowerCase()] ?? type.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

const FLAG_LABELS: Record<string, string> = {
  missing_cost_basis: "Cost unknown",
  missing_fx_rate: "No CAD rate",
  unmatched_transfer: "Transfer not matched",
  duplicate_transfer: "Transfer matched twice",
  transfer_quantity_mismatch: "Transfer units differ",
  sold_more_than_held: "Sold more than held",
  currency_mismatch: "Currency differs",
  registered_transfer: "Moved to or from a registered account",
  possible_superficial_loss: "Possible superficial loss",
  invalid_event: "Event can't be used",
};

export function flagLabel(code: string): string {
  return FLAG_LABELS[code] ?? code.replace(/_/g, " ");
}

/** Flags a price fixes in place: the queue offers an inline cost form for these. */
export function isMissingCost(flag: LedgerFlag): boolean {
  return flag.code === "missing_cost_basis";
}

/** Where a position's average cost comes from, when it is not the account's own trades. */
export function costSource(position: Pick<Position, "broker">): string | null {
  if (position.broker === "coinstats") return "CoinStats average (USD)";
  if (position.broker === "questrade") return "Questrade average";
  return null;
}

// ---------------------------------------------------------------------------
// Grouping and allocation
// ---------------------------------------------------------------------------

export type GroupBy = "none" | "account" | "class" | "currency";

export function groupKey(position: Position, by: GroupBy): string {
  switch (by) {
    case "account":
      return position.account ?? "All non-registered accounts";
    case "class":
      return assetClassLabel(position.asset_type);
    case "currency":
      return position.currency.toUpperCase();
    default:
      return "";
  }
}

export interface PositionGroup {
  key: string;
  positions: Position[];
  /** Sum of known CAD market values. */
  marketValueCad: number;
  /** False when any position in the group has no CAD market value. */
  complete: boolean;
}

/** Groups ordered by CAD market value, largest first. */
export function groupPositions(positions: Position[], by: GroupBy): PositionGroup[] {
  const groups = new Map<string, PositionGroup>();
  for (const position of positions) {
    const key = groupKey(position, by);
    let group = groups.get(key);
    if (!group) {
      group = { key, positions: [], marketValueCad: 0, complete: true };
      groups.set(key, group);
    }
    group.positions.push(position);
    if (position.market_value_cad == null) group.complete = false;
    else group.marketValueCad += position.market_value_cad;
  }
  return Array.from(groups.values()).sort((a, b) => b.marketValueCad - a.marketValueCad);
}

export interface AllocationSlice {
  key: string;
  valueCad: number;
  /** Share of the known total, 0..1. */
  share: number;
}

/** Allocation by account, asset class or currency over positions with a known CAD value. */
export function allocation(positions: Position[], by: Exclude<GroupBy, "none">): AllocationSlice[] {
  const groups = groupPositions(
    positions.filter((p) => p.market_value_cad != null && p.market_value_cad > 0),
    by,
  );
  const total = groups.reduce((sum, g) => sum + g.marketValueCad, 0);
  return groups.map((g) => ({ key: g.key, valueCad: g.marketValueCad, share: total > 0 ? g.marketValueCad / total : 0 }));
}

/** Tickers held but not valued (no price, or no CAD rate). */
export function unvalued(positions: Position[]): string[] {
  return Array.from(new Set(positions.filter((p) => p.market_value_cad == null).map((p) => p.ticker))).sort();
}

/**
 * Investment account balances the ledger doesn't value: the latest timeline
 * point's investments minus its priced holdings (balance-only accounts, plus
 * uninvested cash in linked accounts). `null` without a timeline.
 */
export function balanceOnlyInvestments(points: TimelinePoint[]): number | null {
  const last = points[points.length - 1];
  if (!last) return null;
  return Math.max(0, last.investments - last.holdings);
}

// ---------------------------------------------------------------------------
// Manual entry
// ---------------------------------------------------------------------------

export interface ManualEventDraft {
  date: string;
  account: string;
  broker: string;
  account_type: string;
  type: string;
  ticker: string;
  quantity: string;
  price: string;
  amount: string;
  currency: string;
  fees: string;
  fx_rate: string;
  asset_type: string;
  notes: string;
}

export const ASSET_TYPES = ["stock", "etf", "crypto", "bond", "other"] as const;

export function emptyDraft(today: string): ManualEventDraft {
  return {
    date: today,
    account: "",
    broker: "",
    account_type: "non_registered",
    type: "BUY",
    ticker: "",
    quantity: "",
    price: "",
    amount: "",
    currency: "CAD",
    fees: "",
    fx_rate: "",
    asset_type: "stock",
    notes: "",
  };
}

/** Which fields an event type uses (the CSV rules in docs/TRADE_LEDGER.md). */
export function fieldsFor(type: string): { ticker: boolean; quantity: boolean; price: boolean; amount: boolean } {
  switch (type) {
    case "BUY":
    case "SELL":
      return { ticker: true, quantity: true, price: true, amount: false };
    case "TRANSFER_IN":
    case "TRANSFER_OUT":
      return { ticker: true, quantity: true, price: true, amount: false };
    case "SPLIT":
      return { ticker: true, quantity: true, price: false, amount: false };
    case "DIV":
      return { ticker: true, quantity: false, price: false, amount: true };
    default:
      return { ticker: false, quantity: false, price: false, amount: true };
  }
}

/** The JSON body for `POST /v1/ledger/events`: blanks dropped, numbers left as strings for exact Decimals. */
export function draftToPayload(draft: ManualEventDraft): Record<string, string> {
  const used = fieldsFor(draft.type);
  const payload: Record<string, string> = {
    date: draft.date,
    type: draft.type,
    currency: draft.currency.trim().toUpperCase(),
  };
  const optional: [keyof ManualEventDraft, boolean][] = [
    ["account", true],
    ["broker", true],
    ["account_type", true],
    ["ticker", used.ticker],
    ["quantity", used.quantity],
    ["price", used.price],
    ["amount", used.amount],
    ["fees", true],
    ["fx_rate", true],
    ["asset_type", used.ticker],
    ["notes", true],
  ];
  for (const [field, applies] of optional) {
    const value = draft[field].trim();
    if (applies && value) payload[field] = field === "ticker" ? value.toUpperCase() : value;
  }
  return payload;
}
