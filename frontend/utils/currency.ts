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

/** The symbol en-CA shows for a currency: "$" for CAD, "US$", "R$", "€"... */
function currencyPrefix(currencyCode: string): string {
  const code = (currencyCode || "CAD").toUpperCase();
  try {
    const part = new Intl.NumberFormat("en-CA", { style: "currency", currency: code })
      .formatToParts(0)
      .find((p) => p.type === "currency");
    return part?.value ?? `${code} `;
  } catch {
    return `${code} `;
  }
}

/** Masked amount with the same symbol the visible amount would show. */
function privateCurrencyMask(currencyCode: string, length = 10): string {
  return `${currencyPrefix(currencyCode)}${"*".repeat(length)}`;
}

/** Drop the sign of amounts that display as zero, so nothing shows "-$0.00". */
function displayable(amount: number, smallestShown: number): number {
  if (!Number.isFinite(amount)) return 0;
  return Math.abs(amount) < smallestShown / 2 ? 0 : amount;
}

/** Compact form: whole dollars under 1,000 ("$98"), one decimal above ("$1.9K"). */
function compactFractionDigits(amount: number): number {
  return Math.abs(amount) < 1000 ? 0 : 1;
}

export function formatCurrency(
  amount: number,
  currencyCode: string = "CAD",
  opts?: FormatCurrencyOptions,
): string {
  if (opts?.private) {
    return privateCurrencyMask(currencyCode);
  }
  return new Intl.NumberFormat("en-CA", {
    style: "currency",
    currency: currencyCode || "CAD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(displayable(amount, 0.01));
}

export function formatCurrencyCompact(
  amount: number,
  currencyCode: string = "CAD",
  opts?: FormatCurrencyOptions,
): string {
  if (opts?.private) {
    return privateCurrencyMask(currencyCode, 6);
  }
  const value = displayable(amount, 1);
  return new Intl.NumberFormat("en-CA", {
    style: "currency",
    currency: currencyCode || "CAD",
    notation: "compact",
    minimumFractionDigits: 0,
    maximumFractionDigits: compactFractionDigits(value),
  }).format(value);
}

export function getCurrencySymbol(currencyCode: string = "CAD"): string {
  return currencyPrefix(currencyCode).trim();
}

export interface FormatMoneyOptions extends FormatCurrencyOptions {
  /** Compact notation ("$1.2K", "$98"). */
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
  const digits = opts.fractionDigits ?? 2;
  const value = displayable(amount, opts.compact ? 1 : 10 ** -digits);
  return new Intl.NumberFormat("en-CA", {
    style: "currency",
    currency: currencyCode || "CAD",
    signDisplay: opts.signed ? "exceptZero" : "auto",
    ...(opts.compact
      ? { notation: "compact" as const, minimumFractionDigits: 0, maximumFractionDigits: compactFractionDigits(value) }
      : { minimumFractionDigits: digits, maximumFractionDigits: digits }),
  }).format(value);
}

/** Percent with an explicit sign option; `value` is already a percentage (12.5 → "12.5%"). */
export function formatPercent(value: number, opts: { fractionDigits?: number; signed?: boolean } = {}): string {
  const digits = opts.fractionDigits ?? 2;
  if (!Number.isFinite(value)) value = 0;
  const body = Math.abs(value).toFixed(digits);
  const sign = value > 0 && opts.signed ? "+" : value < 0 ? "-" : "";
  return `${sign}${body}%`;
}
