import React from "react";
import { render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { format, subDays } from "date-fns";

import AccountDetailPage from "@/pages/accounts/[kind]/[id]";
import type { AccountDetail } from "@/utils/accounts";

let mockQuery: Record<string, string> = { kind: "liability", id: "3" };

jest.mock("next/router", () => ({
  useRouter: () => ({ pathname: "/accounts/[kind]/[id]", query: mockQuery, isReady: true, push: jest.fn() }),
}));
jest.mock("@/components/layout/PageLayout", () => ({
  __esModule: true,
  default: ({ children }: { children: React.ReactNode }) => <main>{children}</main>,
  PageHeader: ({ title, description }: { title: string; description?: string }) => (
    <div>
      <h1>{title}</h1>
      <p>{description}</p>
    </div>
  ),
}));
jest.mock("@/components/accounts/BalanceHistoryChart", () => ({
  BalanceHistoryChart: ({ points }: { points: unknown[] }) => <div data-testid="balance-chart" data-points={points.length} />,
}));

const daysAgo = (n: number) => format(subDays(new Date(), n), "yyyy-MM-dd");

// Synthetic card: no real names, numbers or balances.
const detail: AccountDetail = {
  account: {
    id: "liability:3",
    name: "Example Visa ****8813",
    kind: "credit",
    balance: 1250,
    currency: "CAD",
    institution: "Example Bank",
    last4: "8813",
    liability_type: "credit_card",
    credit_limit: 5000,
    available_credit: 3750,
    utilization: 0.25,
    apr: 0.1999,
    minimum_payment: 45,
    next_payment_due: "2026-12-18",
    last_statement_balance: 1100,
    last_statement_date: "2026-11-20",
    balance_as_of: daysAgo(3),
    freshness: "current",
  },
  history: [
    { as_of: daysAgo(150), balance: 800 },
    { as_of: daysAgo(60), balance: 1000 },
    { as_of: daysAgo(3), balance: 1250 },
  ],
  recent_transactions: [
    {
      id: 11,
      description: "Corner Grocery",
      merchant: "Corner Grocery",
      amount: -64.2,
      currency: "CAD",
      type: "expense",
      category: "Groceries",
      date: `${daysAgo(4)}T00:00:00Z`,
      account: "Example Visa ****8813",
    },
    {
      id: 12,
      description: "Card payment",
      amount: 500,
      currency: "CAD",
      type: "transfer",
      category: "Transfer",
      date: `${daysAgo(10)}T00:00:00Z`,
      account: "Example Visa ****8813",
    },
  ],
};

function renderPage(reply: { status: number; body: unknown } = { status: 200, body: detail }) {
  const fetchMock = jest.fn(async () => ({ ok: reply.status < 400, status: reply.status, json: async () => reply.body }) as Response);
  global.fetch = fetchMock as unknown as typeof fetch;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <AccountDetailPage />
    </QueryClientProvider>,
  );
  return fetchMock;
}

beforeEach(() => {
  localStorage.clear();
  mockQuery = { kind: "liability", id: "3" };
});

describe("Account detail page", () => {
  it("shows a card's limit, utilization, payment, history and transactions", async () => {
    const fetchMock = renderPage();

    expect(await screen.findByRole("heading", { level: 1, name: "Example Visa ****8813" })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/v1/accounts/liability/3"), expect.anything());

    const limit = screen.getByText("Credit limit").parentElement as HTMLElement;
    expect(within(limit).getByText("$5,000.00")).toBeInTheDocument();
    expect(screen.getByRole("meter", { name: "Credit used" })).toHaveAttribute("aria-valuenow", "25");
    expect(within(screen.getByText("Next payment").parentElement as HTMLElement).getByText(/^Dec 18\b/)).toBeInTheDocument();
    expect(screen.getByText("19.99%")).toBeInTheDocument();

    expect(screen.getByRole("heading", { name: "Amount owed over time" })).toBeInTheDocument();
    expect(screen.getByTestId("balance-chart")).toHaveAttribute("data-points", "3");

    const transactions = screen.getByRole("region", { name: "Recent transactions" });
    expect(within(transactions).getByText("Corner Grocery")).toBeInTheDocument();
    expect(within(transactions).getByText("-$64.20")).toBeInTheDocument();
    expect(within(transactions).getByText("$500.00")).toBeInTheDocument();
  });

  it("says when the account does not exist", async () => {
    renderPage({ status: 404, body: { detail: "Account not found" } });
    expect(await screen.findByRole("heading", { name: "Account not found" })).toBeInTheDocument();
  });

  it("does not call the API for a malformed link", () => {
    mockQuery = { kind: "holding", id: "1" };
    const fetchMock = renderPage();
    expect(screen.getByRole("heading", { name: "Account not found" })).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
