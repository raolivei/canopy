import type { Account } from "@/utils/accounts";
import type { Position, TimelinePoint } from "@/utils/investments";
import { changeSince, freshness, incompleteReasons, topHoldings, upcomingPayments } from "@/utils/overview";

// Synthetic data only.
const point = (date: string, net_worth: number, over: Partial<TimelinePoint> = {}): TimelinePoint => ({
  date,
  net_worth,
  investments: 0,
  holdings: 0,
  cash: 0,
  debt: 0,
  complete: true,
  unpriced: [],
  unconverted: {},
  stale_accounts: 0,
  ...over,
});

const card = (id: string, over: Partial<Account>): Account => ({
  id,
  name: id,
  kind: "credit",
  balance: 100,
  currency: "CAD",
  ...over,
});

const holding = (ticker: string, account: string, value: number | null, gain: number | null): Position => ({
  ticker,
  name: ticker,
  asset_type: "etf",
  currency: "CAD",
  account,
  broker: "broker-a",
  account_type: "tfsa",
  registered: true,
  quantity: 1,
  average_cost: null,
  cost: null,
  average_cost_cad: null,
  cost_cad: null,
  price: null,
  price_as_of: value == null ? null : "2026-11-28",
  market_value: value,
  market_value_cad: value,
  unrealized_gain: gain,
  unrealized_gain_cad: gain,
  unrealized_pct: null,
  weight: null,
  first_acquired: null,
  flags: [],
});

describe("changeSince", () => {
  const points = [point("2025-11-30", 800), point("2026-10-31", 1000), point("2026-12-05", 1100)];

  it("compares the latest point with an earlier one", () => {
    expect(changeSince(points, 1)).toEqual({ amount: 100, pct: 10, from: "2026-10-31" });
    expect(changeSince(points, 2)).toEqual({ amount: 300, pct: 37.5, from: "2025-11-30" });
    expect(changeSince(points, 3)).toBeNull();
  });

  it("does not compare a partial valuation with a complete one", () => {
    const partial = point("2026-11-30", 700, { complete: false, unpriced: ["XYZ"] });
    expect(changeSince([points[1], partial], 1)).toBeNull();
    expect(changeSince([partial, points[2]], 1)).toBeNull();
  });

  it("has no percent from a net worth at or below zero", () => {
    expect(changeSince([point("2026-10-31", -50), point("2026-11-30", 50)], 1)?.pct).toBeNull();
  });
});

describe("incompleteReasons", () => {
  it("names what's missing", () => {
    expect(incompleteReasons(point("2026-11-30", 0, { unpriced: ["ABC"], unconverted: { BRL: 50 }, stale_accounts: 1 }), 45)).toEqual([
      "ABC not priced",
      "no CAD rate for BRL",
      "1 balance older than 45 days",
    ]);
    expect(incompleteReasons(point("2026-11-30", 0), 45)).toEqual([]);
  });
});

describe("upcomingPayments", () => {
  it("lists due payments soonest first, then other balances by utilization", () => {
    const accounts = [
      card("late", { next_payment_due: "2026-12-20" }),
      card("soon", { next_payment_due: "2026-12-08" }),
      card("past", { next_payment_due: "2026-11-20", utilization: 0.1 }),
      card("high", { utilization: 0.8 }),
      card("paid", { balance: 0 }),
      { ...card("chequing", {}), kind: "checking" as const },
    ];
    expect(upcomingPayments(accounts, "2026-12-07").map((a) => a.id)).toEqual(["soon", "late", "high", "past"]);
  });
});

describe("topHoldings", () => {
  it("adds one security across accounts and leaves unvalued ones out", () => {
    const top = topHoldings([
      holding("XYZ.TO", "TFSA-1", 300, 30),
      holding("XYZ.TO", "NR-A", 200, null),
      holding("ABC", "NR-A", 400, 40),
      holding("NOPRICE", "NR-A", null, null),
    ]);
    expect(top).toEqual([
      { ticker: "XYZ.TO", name: "XYZ.TO", valueCad: 500, gainCad: null, accounts: 2 },
      { ticker: "ABC", name: "ABC", valueCad: 400, gainCad: 40, accounts: 1 },
    ]);
  });
});

describe("freshness", () => {
  it("counts current and stale balances and finds the oldest price", () => {
    const accounts = [card("a", { freshness: "current" }), card("b", { freshness: "stale" }), card("c", { freshness: "current" })];
    const positions = [holding("A", "x", 1, 0), { ...holding("B", "x", 1, 0), price_as_of: "2026-11-02" }];
    expect(freshness(accounts, positions)).toEqual({ current: 2, stale: 1, oldestPrice: "2026-11-02" });
  });
});
