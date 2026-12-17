import React from "react";
import { render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { axe, toHaveNoViolations } from "jest-axe";

import Overview from "@/pages/index";
import type { AccountsResponse } from "@/utils/accounts";
import type { PositionsResponse, TimelineResponse } from "@/utils/investments";

expect.extend(toHaveNoViolations);

jest.mock("next/router", () => ({
  useRouter: () => ({ pathname: "/", query: {}, isReady: true, push: jest.fn(), replace: jest.fn() }),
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
jest.mock("@/components/overview/NetWorthChart", () => ({ NetWorthChart: () => <div data-testid="networth-chart" /> }));

// Synthetic figures only.
const blank = { holdings: 0, unpriced: [] as string[], unconverted: {}, stale_accounts: 0, complete: true };
const timeline: TimelineResponse = {
  currency: "CAD",
  stale_after_days: 45,
  points: [
    { ...blank, date: "2026-10-31", net_worth: 10000, investments: 8000, cash: 3000, debt: 1000 },
    {
      ...blank,
      date: "2026-11-30",
      net_worth: 11000,
      investments: 9000,
      cash: 3200,
      debt: 1200,
      complete: false,
      unconverted: { BRL: 50 },
    },
  ],
};

const accounts: AccountsResponse = {
  summary: { total_cash: 3200, total_debt: 1200, net_cash: 2000, currency: "CAD" },
  accounts: [
    { id: "asset:1", name: "Everyday chequing", kind: "checking", balance: 3200, currency: "CAD", freshness: "current" },
    {
      id: "liability:2",
      name: "Example Visa ****8813",
      kind: "credit",
      balance: 1200,
      currency: "CAD",
      credit_limit: 4000,
      utilization: 0.3,
      minimum_payment: 40,
      next_payment_due: "2099-01-15",
      freshness: "stale",
    },
  ],
  totals_by_currency: {
    CAD: { cash: 3200, debt: 1200, net: 2000 },
    USD: { cash: 0, debt: 0, net: 0 },
  },
  totals_combined: {
    CAD: { cash: 3200, debt: 1200, net: 2000, currency: "CAD" },
    USD: { cash: 0, debt: 0, net: 0, currency: "USD" },
  },
  fx: { usd_cad_rate: 1.4, as_of_date: "2026-11-28", source: "test", is_stale: false },
};

const positions: PositionsResponse = {
  view: "account",
  as_of: "2026-12-01",
  source: "Trade ledger",
  totals: { market_value_cad: 9000, cost_cad: 7500, unrealized_gain_cad: 1500, unrealized_pct: 0.2, complete: true },
  positions: [
    {
      ticker: "XYZ.TO",
      name: "Sample ETF",
      asset_type: "etf",
      currency: "CAD",
      account: "TFSA-1",
      broker: "broker-a",
      account_type: "tfsa",
      registered: true,
      quantity: 100,
      average_cost: 75,
      cost: 7500,
      average_cost_cad: 75,
      cost_cad: 7500,
      price: 90,
      price_as_of: "2026-11-28",
      market_value: 9000,
      market_value_cad: 9000,
      unrealized_gain: 1500,
      unrealized_gain_cad: 1500,
      unrealized_pct: 0.2,
      weight: 1,
      first_acquired: "2025-01-10",
      flags: [],
    },
  ],
  fx_rates: [],
  flags: [],
};

const ok = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as Response;

function renderOverview(points = timeline, portfolio = positions) {
  global.fetch = jest.fn(async (url: string) => {
    const path = url.replace(/^https?:\/\/[^/]+/, "");
    if (path.startsWith("/v1/networth/timeline")) return ok(points);
    if (path.startsWith("/v1/accounts")) return ok(accounts);
    if (path.startsWith("/v1/portfolio/positions")) return ok(portfolio);
    if (path.startsWith("/v1/transactions"))
      return ok([
        { id: 1, description: "Grocery store", amount: -42.5, currency: "CAD", date: "2026-12-03T00:00:00", category: "Groceries" },
      ]);
    throw new Error(`unexpected ${path}`);
  }) as unknown as typeof fetch;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Overview />
    </QueryClientProvider>,
  );
}

beforeEach(() => localStorage.clear());

describe("Overview", () => {
  it("explains an incomplete valuation without presenting a spurious gain", async () => {
    renderOverview();
    expect(await screen.findByText("$11,000.00")).toBeInTheDocument();
    expect(screen.queryByText("+$1,000.00")).toBeNull();
    expect(screen.queryByText("+10.00%")).toBeNull();
    expect(screen.getByText(/Incomplete: no CAD rate for BRL/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Investments.*\$9,000\.00/ })).toHaveAttribute("href", "/investments");
  });

  it("distinguishes stale balances from missing values and explains unknown gains", async () => {
    const current = { ...timeline.points[1], ...blank, stale_accounts: 1 };
    renderOverview({ ...timeline, points: [timeline.points[0], current] }, {
      ...positions,
      totals: { ...positions.totals, unrealized_gain_cad: null, unrealized_pct: null, complete: false },
    });
    expect(await screen.findByText(/Includes 1 balance older than 45 days/)).toBeInTheDocument();
    expect(screen.getByText("+$1,000.00")).toBeInTheDocument();
    expect(await screen.findByText("Unrealized gain unavailable")).toBeInTheDocument();
  });

  it("lists card payments, top holdings, recent transactions and freshness", async () => {
    renderOverview();
    const payments = await screen.findByRole("region", { name: "Upcoming payments" });
    const visa = await within(payments).findByRole("link", { name: /Example Visa/ });
    expect(visa).toHaveAttribute("href", "/accounts/liability/2");
    expect(within(visa).getByText(/Due Jan 15, 2099/)).toBeInTheDocument();
    expect(within(visa).getByText("30% used")).toBeInTheDocument();

    const investments = screen.getByRole("region", { name: "Investments" });
    expect(await within(investments).findByRole("link", { name: /XYZ\.TO/ })).toHaveAttribute("href", "/investments/XYZ.TO");

    expect(await screen.findByText("Grocery store")).toBeInTheDocument();
    expect(screen.getByText(/1 stale/)).toBeInTheDocument();
    expect(screen.getByText(/USD\/CAD 1\.4000/)).toBeInTheDocument();
  });

  it("invites an import when there is nothing yet", async () => {
    renderOverview({ ...timeline, points: [] });
    expect(await screen.findByText("Nothing to add up yet")).toBeInTheDocument();
  });

  it("has no accessibility violations", async () => {
    const { container } = renderOverview();
    await screen.findByText("Grocery store");
    expect(await axe(container)).toHaveNoViolations();
  });
});
