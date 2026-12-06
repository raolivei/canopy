// Money formatting for Canopy. Reporting is in CAD (with a USD view); ledger
// and exchange rows can carry any ISO currency, so every formatter takes the
// currency code. All output is en-CA.
//
// UI code should prefer `useMoney()` or `<Money>`: they apply privacy mode.

export const CAD = "CAD" as const;

export interface Currency {
  code: "CAD";
  symbol: "C$";
  name: "Canadian Dollar";
}

export const CAD_CURRENCY: Currency = {
  code: "CAD",
  symbol: "C$",
  name: "Canadian Dollar",
};

export const CURRENCIES: Currency[] = [CAD_CURRENCY];

export interface FormatCurrencyOptions {
  /** When true, mask the numeric value with asterisks (privacy). */
  private?: boolean;
}

/** Placeholder string roughly matching formatted currency width. */
function privateCurrencyMask(currencyCode: string): string {
  const c = (currencyCode || "CAD").toUpperCase();
  const body = "*".repeat(10);
  if (c === "USD") return `$${body}`;
  if (c === "CAD") return `CA$${body}`;
  return `${c} ${body}`;
}

export function formatCurrency(
  amount: number,
  currencyCode: string = "CAD",
  opts?: FormatCurrencyOptions,
): string {
  if (opts?.private) {
    return privateCurrencyMask(currencyCode);
  }
  if (!Number.isFinite(amount)) amount = 0;
  return new Intl.NumberFormat("en-CA", {
    style: "currency",
    currency: currencyCode || "CAD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(amount);
}

export function formatCurrencyCompact(
  amount: number,
  currencyCode: string = "CAD",
  opts?: FormatCurrencyOptions,
): string {
  if (opts?.private) {
    const c = (currencyCode || "CAD").toUpperCase();
    const body = "*".repeat(6);
    if (c === "USD") return `$${body}`;
    if (c === "CAD") return `CA$${body}`;
    return `${c} ${body}`;
  }
  if (!Number.isFinite(amount)) amount = 0;
  return new Intl.NumberFormat("en-CA", {
    style: "currency",
    currency: currencyCode || "CAD",
    notation: "compact",
    minimumFractionDigits: 0,
    maximumFractionDigits: 1,
  }).format(amount);
}

export function getCurrencySymbol(_currencyCode: string = "CAD"): string {
  return "C$";
}

export interface FormatMoneyOptions extends FormatCurrencyOptions {
  /** Compact notation (CA$1.2K). */
  compact?: boolean;
  /** Prefix positive values with "+" (gains, deltas). */
  signed?: boolean;
  /** Fraction digits for the full (non-compact) form. Default 2. */
  fractionDigits?: number;
}

/** One formatter for every money surface: full or compact, optionally signed. */
export function formatMoney(
  amount: number,
  currencyCode: string = "CAD",
  opts: FormatMoneyOptions = {},
): string {
  if (opts.private) {
    return opts.compact
      ? formatCurrencyCompact(amount, currencyCode, { private: true })
      : formatCurrency(amount, currencyCode, { private: true });
  }
  if (!Number.isFinite(amount)) amount = 0;
  const digits = opts.fractionDigits ?? 2;
  return new Intl.NumberFormat("en-CA", {
    style: "currency",
    currency: currencyCode || "CAD",
    signDisplay: opts.signed ? "exceptZero" : "auto",
    ...(opts.compact
      ? { notation: "compact" as const, minimumFractionDigits: 0, maximumFractionDigits: 1 }
      : { minimumFractionDigits: digits, maximumFractionDigits: digits }),
  }).format(amount);
}

/** Percent with an explicit sign option; `value` is already a percentage (12.5 → "12.5%"). */
export function formatPercent(value: number, opts: { fractionDigits?: number; signed?: boolean } = {}): string {
  const digits = opts.fractionDigits ?? 2;
  if (!Number.isFinite(value)) value = 0;
  const body = Math.abs(value).toFixed(digits);
  const sign = value > 0 && opts.signed ? "+" : value < 0 ? "-" : "";
  return `${sign}${body}%`;
}
