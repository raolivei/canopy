import React from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { axe, toHaveNoViolations } from "jest-axe";

import InvestmentsPage from "@/pages/investments";
import HoldingPage from "@/pages/investments/[ticker]";
import type { Position, PositionsResponse, TradeEvent } from "@/utils/investments";

expect.extend(toHaveNoViolations);

let mockQuery: Record<string, string> = {};
jest.mock("next/router", () => ({
  useRouter: () => ({ pathname: "/investments", query: mockQuery, isReady: true, push: jest.fn(), replace: jest.fn() }),
}));
jest.mock("@/components/layout/PageLayout", () => ({
  __esModule: true,
  default: ({ children }: { children: React.ReactNode }) => <main>{children}</main>,
  PageHeader: ({ title, actions }: { title: string; actions?: React.ReactNode }) => (
    <div>
      <h1>{title}</h1>
      {actions}
    </div>
  ),
}));
jest.mock("@/components/investments/ValueHistoryChart", () => ({
  ValueHistoryChart: () => <div data-testid="value-chart" />,
}));

// Synthetic ledger: no real accounts, tickers or amounts.
function position(over: Partial<Position>): Position {
  return {
    ticker: "XYZ.TO",
    name: "Sample ETF",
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

const accountView: PositionsResponse = {
  view: "account",
  as_of: "2026-12-01",
  source: "Trade ledger",
  totals: { market_value_cad: 1000, cost_cad: 800, unrealized_gain_cad: 200, unrealized_pct: 0.25, complete: false },
  positions: [
    position({}),
    position({
      ticker: "TOKEN",
      name: "Token",
      asset_type: "crypto",
      currency: "USD",
      account: "CoinStats Wallet",
      broker: "coinstats",
      account_type: "non_registered",
      registered: false,
      quantity: 0.12345678,
      market_value_cad: 400,
      cost_cad: 300,
      unrealized_gain_cad: 100,
      weight: 0.4,
    }),
    position({
      ticker: "GIFT",
      name: "Gifted shares",
      asset_type: "stock",
      account: "NR-A",
      account_type: "non_registered",
      average_cost: null,
      cost: null,
      cost_cad: null,
      price: null,
      market_value: null,
      market_value_cad: null,
      unrealized_gain_cad: null,
      unrealized_pct: null,
      weight: null,
      flags: ["missing_cost_basis"],
    }),
  ],
  fx_rates: [{ currency: "USD", rate: 1.4, as_of: "2026-11-30" }],
  flags: [
    {
      code: "missing_cost_basis",
      message: "GIFT in NR-A was transferred in without a cost.",
      account: "NR-A",
      ticker: "GIFT",
      event_ids: [42],
    },
  ],
};

const taxView: PositionsResponse = {
  ...accountView,
  view: "tax",
  positions: [
    position({
      ticker: "TOKEN",
      account: null,
      broker: null,
      account_type: null,
      registered: null,
      average_cost_cad: 2430,
      cost_cad: 300,
      market_value_cad: 400,
    }),
  ],
};

const events: TradeEvent[] = [
  {
    id: 7,
    date: "2026-03-02",
    settlement_date: null,
    type: "BUY",
    account: "NR-A",
    ticker: "XYZ.TO",
    quantity: 2,
    price: 55,
    amount: null,
    currency: "CAD",
    fees: 0,
    fx_rate_to_cad: null,
    transfer_id: null,
    source: "manual",
    import_batch_id: null,
    notes: null,
  },
  { ...events_ws() },
];

function events_ws(): TradeEvent {
  return {
    id: 8,
    date: "2026-01-15",
    settlement_date: "2026-01-16",
    type: "BUY",
    account: "TFSA-1",
    ticker: "XYZ.TO",
    quantity: 10,
    price: 50,
    amount: null,
    currency: "CAD",
    fees: 0,
    fx_rate_to_cad: null,
    transfer_id: null,
    source: "wealthsimple",
    import_batch_id: null,
    notes: null,
  };
}

const ok = (body: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: "", json: async () => body }) as Response;

type Call = { url: string; init?: RequestInit };
let calls: Call[] = [];

function mockApi(overrides: Partial<Record<string, unknown>> = {}) {
  calls = [];
  global.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const path = url.replace(/^https?:\/\/[^/]+/, "");
    if (init?.method === "PATCH") return ok({});
    if (init?.method === "DELETE") return { ok: true, status: 204, json: async () => undefined } as unknown as Response;
    if (path.startsWith("/v1/ledger/import/preview"))
      return ok(
        overrides.preview ?? {
          filename: "trades.csv",
          committed: false,
          batch_id: null,
          rows_total: 3,
          rows_new: 2,
          rows_duplicate: 1,
          rows_error: 0,
          file_errors: [],
          file_warnings: [],
          accounts_to_create: ["NR-B"],
          assets_to_create: [],
          rows: [],
        },
      );
    if (path.startsWith("/v1/ledger/import/commit"))
      return ok({
        filename: "trades.csv",
        committed: true,
        batch_id: "b-1",
        rows_total: 3,
        rows_new: 2,
        rows_duplicate: 1,
        rows_error: 0,
        file_errors: [],
        file_warnings: [],
        accounts_to_create: [],
        assets_to_create: [],
        rows: [],
      });
    if (path.startsWith("/v1/portfolio/positions"))
      return ok(path.includes("view=tax") ? taxView : (overrides.positions ?? accountView));
    if (path.startsWith("/v1/networth/timeline"))
      return ok({
        currency: "CAD",
        stale_after_days: 45,
        points: [
          { date: "2026-10-31", net_worth: 0, investments: 1100, holdings: 900, cash: 0, debt: 0, complete: true, unpriced: [], unconverted: {}, stale_accounts: 0 },
          { date: "2026-11-30", net_worth: 0, investments: 1250, holdings: 1000, cash: 0, debt: 0, complete: true, unpriced: [], unconverted: {}, stale_accounts: 0 },
        ],
      });
    if (path.startsWith("/v1/portfolio/realized"))
      return ok({ view: "tax", year: null, gains_cad_by_year: { [String(new Date().getFullYear())]: 150 }, realized: [] });
    if (path.startsWith("/v1/portfolio/income")) return ok({ year: null, total_cad: 25, complete: true, dividends: [] });
    if (path.startsWith("/v1/ledger/events")) return ok(events);
    if (path.startsWith("/v1/ledger/accounts")) return ok([]);
    throw new Error(`unexpected ${path}`);
  }) as unknown as typeof fetch;
}

function renderWithClient(node: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

const metric = (label: string) => (screen.getByText(label).parentElement as HTMLElement);

beforeEach(() => {
  localStorage.clear();
  mockQuery = {};
});

describe("Investments page", () => {
  it("shows the ledger's value, cost, gains, income and what it couldn't value", async () => {
    mockApi();
    renderWithClient(<InvestmentsPage />);

    expect(await screen.findByText("$1,000.00")).toBeInTheDocument();
    expect(screen.getByText("+$200.00")).toBeInTheDocument();
    expect(screen.getByText(/GIFT not valued/)).toBeInTheDocument();
    expect(within(metric("Cost")).getByText("$800.00")).toBeInTheDocument();
    await waitFor(() => expect(within(metric(`Taxable gains ${new Date().getFullYear()}`)).getByText("+$150.00")).toBeInTheDocument());
    // Balance-only accounts: the latest timeline point's 1,250 of investments less 1,000 of ledger holdings.
    await waitFor(() => expect(within(metric("Balance-only accounts")).getByText("$250.00")).toBeInTheDocument());
  });

  it("lists every holding with units, average cost, gain, weight and its cost source", async () => {
    mockApi();
    renderWithClient(<InvestmentsPage />);

    const token = (await screen.findByRole("link", { name: "TOKEN" })).closest("tr") as HTMLElement;
    expect(within(token).getByText("0.12345678")).toBeInTheDocument();
    expect(within(token).getByText("CoinStats average (USD)")).toBeInTheDocument();
    expect(within(token).getByText("40.0%")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "TOKEN" })).toHaveAttribute("href", "/investments/TOKEN");

    const gift = screen.getByRole("link", { name: "GIFT" }).closest("tr") as HTMLElement;
    expect(within(gift).getByText("Cost unknown")).toBeInTheDocument();
    expect(within(gift).queryByText("$0.00")).not.toBeInTheDocument();
  });

  it("switches to the CRA ACB pool and groups by account", async () => {
    mockApi();
    renderWithClient(<InvestmentsPage />);
    await screen.findByRole("link", { name: "TOKEN" });

    fireEvent.click(within(screen.getByRole("group", { name: "Group holdings by" })).getByRole("button", { name: "Account" }));
    expect(screen.getByRole("region", { name: "TFSA-1" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "NR-A" })).toBeInTheDocument();

    fireEvent.click(within(screen.getByRole("group", { name: "Cost view" })).getByRole("button", { name: "Tax (ACB)" }));
    expect(await screen.findByText("ACB / unit")).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("view=tax"))).toBe(true);
    // Account grouping doesn't apply to a pool across accounts.
    expect(within(screen.getByRole("group", { name: "Group holdings by" })).queryByRole("button", { name: "Account" })).toBeNull();
    expect(screen.queryByRole("link", { name: "GIFT" })).toBeNull();
  });

  it("fixes a missing cost from the attention list", async () => {
    mockApi();
    renderWithClient(<InvestmentsPage />);
    const attention = await screen.findByRole("region", { name: /Needs attention/ });

    fireEvent.change(within(attention).getByLabelText(/Cost per unit/), { target: { value: "12.50" } });
    fireEvent.click(within(attention).getByRole("button", { name: "Save cost" }));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "PATCH")).toBe(true));
    const patch = calls.find((c) => c.init?.method === "PATCH") as Call;
    expect(patch.url).toContain("/v1/ledger/events/42");
    expect(JSON.parse(String(patch.init?.body))).toEqual({ price: "12.50" });
  });

  it("shows allocation by class, account and currency", async () => {
    mockApi();
    renderWithClient(<InvestmentsPage />);
    await screen.findByRole("link", { name: "TOKEN" });

    fireEvent.click(screen.getByRole("tab", { name: /Allocation/ }));
    const byClass = screen.getByRole("list", { name: "By asset class" });
    expect(within(byClass).getByText("ETFs")).toBeInTheDocument();
    expect(within(byClass).getByText("60.0%")).toBeInTheDocument();
    expect(screen.getByText(/Not included \(no price or rate\): GIFT/)).toBeInTheDocument();
  });

  it("previews a trade CSV before importing it, and deletes only hand-entered events", async () => {
    mockApi();
    renderWithClient(<InvestmentsPage />);
    await screen.findByRole("link", { name: "TOKEN" });
    fireEvent.click(screen.getByRole("tab", { name: /Activity/ }));

    const file = new File(["date,account,type,currency\n"], "trades.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText("Trade CSV file"), { target: { files: [file] } });
    expect(await screen.findByText(/Preview/)).toBeInTheDocument();
    expect(screen.getByText(/New accounts: NR-B/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Import 2 rows" }));
    expect(await screen.findByText(/Imported/)).toBeInTheDocument();
    expect(calls.filter((c) => c.url.includes("/import/")).map((c) => c.url.replace(/^.*\/v1/, "/v1"))).toEqual([
      "/v1/ledger/import/preview",
      "/v1/ledger/import/commit",
    ]);

    await screen.findByText("By hand");
    const deletes = screen.getAllByRole("button", { name: /^Delete / });
    expect(deletes).toHaveLength(1); // the Wealthsimple event would come back on the next import
    fireEvent.click(deletes[0]);
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "DELETE" && c.url.endsWith("/v1/ledger/events/7"))).toBe(true));
  });

  it("hides ledger messages that can contain amounts and units in privacy mode", async () => {
    localStorage.setItem("canopy.privacyMode", "true");
    mockApi();
    renderWithClient(<InvestmentsPage />);
    await screen.findByText(/Needs attention/);
    expect(screen.queryByText(/transferred in without a cost/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Save cost" })).toBeNull();
  });

  it("explains how to start when the ledger is empty", async () => {
    mockApi({ positions: { ...accountView, positions: [], flags: [] } });
    renderWithClient(<InvestmentsPage />);
    expect(await screen.findByText("No holdings in the ledger yet")).toBeInTheDocument();
  });

  it("has no accessibility violations", async () => {
    mockApi();
    const { container } = renderWithClient(<InvestmentsPage />);
    await screen.findByRole("link", { name: "TOKEN" });
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("Holding page", () => {
  it("shows one security across accounts, its ACB pool and its events", async () => {
    mockQuery = { ticker: "TOKEN" };
    mockApi();
    renderWithClient(<HoldingPage />);

    expect(await screen.findByRole("heading", { name: "TOKEN" })).toBeInTheDocument();
    await screen.findByText("Market value");
    expect(within(metric("Market value")).getByText("$400.00")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Tax view (ACB)" })).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/v1/ledger/events") && c.url.includes("ticker=TOKEN"))).toBe(true);
  });
});
