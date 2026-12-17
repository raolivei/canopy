import {
  allocation,
  balanceOnlyInvestments,
  costSource,
  draftToPayload,
  emptyDraft,
  fieldsFor,
  flagLabel,
  groupPositions,
  unvalued,
  type Position,
  type TimelinePoint,
} from "@/utils/investments";

// Synthetic holdings only.
function position(over: Partial<Position>): Position {
  return {
    ticker: "XYZ.TO",
    name: "XYZ",
    asset_type: "etf",
    currency: "CAD",
    account: "TFSA-1",
    broker: "broker-a",
    account_type: "tfsa",
    registered: true,
    quantity: 10,
    average_cost: 50,
    cost: 500,
    average_cost_cad: 50,
    cost_cad: 500,
    price: 60,
    price_as_of: "2026-11-30",
    market_value: 600,
    market_value_cad: 600,
    unrealized_gain: 100,
    unrealized_gain_cad: 100,
    unrealized_pct: 0.2,
    weight: 0.6,
    first_acquired: "2025-01-10",
    flags: [],
    ...over,
  };
}

const positions = [
  position({}),
  position({ ticker: "ABC", asset_type: "stock", currency: "USD", account: "NR-A", market_value_cad: 300 }),
  position({ ticker: "TOKEN", asset_type: "crypto", currency: "USD", account: "CoinStats Wallet", broker: "coinstats", market_value_cad: 100 }),
  position({ ticker: "NOPRICE", asset_type: "stock", account: "NR-A", price: null, market_value: null, market_value_cad: null }),
];

describe("groupPositions", () => {
  it("groups by account, largest value first, and marks groups with an unvalued holding", () => {
    const groups = groupPositions(positions, "account");
    expect(groups.map((g) => [g.key, g.marketValueCad, g.complete])).toEqual([
      ["TFSA-1", 600, true],
      ["NR-A", 300, false],
      ["CoinStats Wallet", 100, true],
    ]);
  });

  it("keeps everything in one group when not grouping", () => {
    expect(groupPositions(positions, "none")).toHaveLength(1);
  });
});

describe("allocation", () => {
  it("shares known CAD values by asset class and leaves unvalued holdings out", () => {
    expect(allocation(positions, "class")).toEqual([
      { key: "ETFs", valueCad: 600, share: 0.6 },
      { key: "Stocks", valueCad: 300, share: 0.3 },
      { key: "Crypto", valueCad: 100, share: 0.1 },
    ]);
    expect(allocation(positions, "currency").map((s) => s.key)).toEqual(["CAD", "USD"]);
    expect(unvalued(positions)).toEqual(["NOPRICE"]);
  });
});

describe("labels", () => {
  it("names cost sources and flags", () => {
    expect(costSource({ broker: "coinstats" })).toBe("CoinStats average (USD)");
    expect(costSource({ broker: "broker-a" })).toBeNull();
    expect(flagLabel("missing_cost_basis")).toBe("Cost unknown");
    expect(flagLabel("something_new")).toBe("something new");
  });
});

describe("balanceOnlyInvestments", () => {
  it("is the latest point's investments not valued from the ledger", () => {
    const point = (investments: number, holdings: number): TimelinePoint => ({
      date: "2026-11-30",
      net_worth: 0,
      investments,
      holdings,
      cash: 0,
      debt: 0,
      complete: true,
      unpriced: [],
      unconverted: {},
      stale_accounts: 0,
    });
    expect(balanceOnlyInvestments([point(100, 100), point(1500, 1000)])).toBe(500);
    expect(balanceOnlyInvestments([])).toBeNull();
  });
});

describe("manual entry", () => {
  it("sends only the fields the event type uses, as exact strings", () => {
    const draft = {
      ...emptyDraft("2026-12-01"),
      account: "NR-A",
      ticker: " xyz.to ",
      quantity: "1.5",
      price: "20.10",
      amount: "999",
      fees: "",
    };
    expect(draftToPayload(draft)).toEqual({
      date: "2026-12-01",
      type: "BUY",
      currency: "CAD",
      account: "NR-A",
      account_type: "non_registered",
      ticker: "XYZ.TO",
      quantity: "1.5",
      price: "20.10",
      asset_type: "stock",
    });
    expect(draftToPayload({ ...draft, type: "DEPOSIT" })).toEqual({
      date: "2026-12-01",
      type: "DEPOSIT",
      currency: "CAD",
      account: "NR-A",
      account_type: "non_registered",
      amount: "999",
    });
    expect(fieldsFor("SPLIT")).toEqual({ ticker: true, quantity: true, price: false, amount: false });
  });
});
