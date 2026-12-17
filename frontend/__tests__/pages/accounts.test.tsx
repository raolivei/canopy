import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { axe, toHaveNoViolations } from "jest-axe";

import AccountsPage from "@/pages/accounts";
import type { Account, AccountsResponse } from "@/utils/accounts";

expect.extend(toHaveNoViolations);

jest.mock("next/router", () => ({
  useRouter: () => ({ pathname: "/accounts", query: {}, isReady: true, push: jest.fn(), replace: jest.fn() }),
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

// Synthetic accounts: no real names, numbers or balances.
const accounts: Account[] = [
  {
    id: "asset:1",
    name: "Everyday chequing",
    kind: "checking",
    balance: 4200,
    currency: "CAD",
    institution: "Example Bank",
    balance_as_of: "2026-11-30",
    freshness: "current",
  },
  {
    id: "asset:2",
    name: "US dollar account",
    kind: "checking",
    balance: 1000,
    currency: "USD",
    institution: "Sample Credit Union",
    balance_as_of: "2026-08-31",
    freshness: "stale",
  },
  {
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
    balance_as_of: "2026-11-28",
    freshness: "current",
  },
  {
    id: "liability:4",
    name: "Example Mastercard ****2047",
    kind: "credit",
    balance: -20,
    currency: "CAD",
    institution: "Sample Credit Union",
    credit_limit: 3000,
    available_credit: 3020,
    utilization: 0,
    balance_as_of: "2026-11-25",
    freshness: "current",
  },
  {
    id: "liability:5",
    name: "Example USD card",
    kind: "credit",
    balance: 600,
    currency: "USD",
    institution: "Sample Credit Union",
    credit_limit: 2000,
    available_credit: 1400,
    utilization: 0.3,
    balance_as_of: null,
    freshness: "unknown",
    updated_at: "2026-12-02T09:00:00Z",
  },
  {
    id: "liability:6",
    name: "Car loan (demo)",
    kind: "loan",
    balance: 14500,
    currency: "CAD",
    institution: "Example Bank",
    liability_type: "car_loan",
    apr: 0.0649,
    fixed_payment: 350,
    next_payment_due: "2026-12-15",
    balance_as_of: "2026-11-30",
    freshness: "current",
  },
];

const response: AccountsResponse = {
  summary: { total_cash: 4200, total_debt: 15730, net_cash: -11530, currency: "CAD" },
  accounts,
  totals_by_currency: { CAD: { cash: 4200, debt: 15730, net: -11530 }, USD: { cash: 1000, debt: 600, net: 400 } },
  totals_combined: {
    CAD: { cash: 5600, debt: 16570, net: -10970, currency: "CAD" },
    USD: { cash: 4000, debt: 11835.71, net: -7835.71, currency: "USD" },
  },
  fx: { usd_cad_rate: 1.4, as_of_date: "2026-12-04", source: "test", is_stale: false },
};

const ok = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as Response;

function renderPage(body: AccountsResponse = response) {
  global.fetch = jest.fn(async (url: string) => {
    if (url.includes("/v1/fx/usd-cad")) return ok({ rate: 1.4, as_of_date: "2026-12-04", source: "test", is_stale: false });
    return ok(body);
  }) as unknown as typeof fetch;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AccountsPage />
    </QueryClientProvider>,
  );
}

const row = (name: RegExp) => screen.getByRole("link", { name });

beforeEach(() => localStorage.clear());

describe("Accounts page", () => {
  it("groups cash, credit and loans, and shows what each kind needs", async () => {
    renderPage();

    const cash = await screen.findByRole("region", { name: "Cash" });
    const credit = screen.getByRole("region", { name: "Credit cards & lines of credit" });
    const loans = screen.getByRole("region", { name: "Loans" });

    expect(within(cash).getByText("Everyday chequing")).toBeInTheDocument();
    expect(within(credit).getByText("Example Visa ****8813")).toBeInTheDocument();
    expect(within(loans).getByText("Car loan (demo)")).toBeInTheDocument();

    expect(within(credit).getByRole("meter", { name: "Example Visa ****8813 credit used" })).toHaveAttribute(
      "aria-valuenow",
      "25",
    );
    expect(within(row(/Example Visa/)).getByText(/Due Dec 18/)).toBeInTheDocument();
    expect(within(row(/Example Mastercard/)).getByText("Credit balance")).toBeInTheDocument();
    expect(within(row(/Car loan/)).getByText(/APR 6\.49%/)).toBeInTheDocument();

    expect(within(row(/US dollar account/)).getByText("Stale")).toBeInTheDocument();
    expect(within(row(/Example USD card/)).getByText(/^Updated Dec 2\b/)).toBeInTheDocument();
    expect(row(/Example Visa/)).toHaveAttribute("href", "/accounts/liability/3");
  });

  it("counts card utilization in the selected currency view", async () => {
    renderPage();

    const metric = (await screen.findByText("Card utilization")).parentElement as HTMLElement;
    // Combined (CAD): (1250 + 0 + 600 × 1.4) / (5000 + 3000 + 2000 × 1.4) = 19 %.
    expect(within(metric).getByText("19%")).toBeInTheDocument();

    fireEvent.click(within(screen.getByRole("group", { name: "Currency view" })).getByRole("button", { name: "CAD" }));
    // CAD only: 1250 / 8000 = 16 %; the USD card is left out.
    expect(within(metric).getByText("16%")).toBeInTheDocument();
    expect(within(row(/Example USD card/)).getByText("Not in the CAD view")).toBeInTheDocument();
  });

  it("shows native balances only when the exchange rate is unavailable", async () => {
    renderPage({ ...response, fx: { usd_cad_rate: null, source: null, as_of_date: null, is_stale: true } });
    expect(await screen.findByText(/No exchange rate is available/)).toBeInTheDocument();
    expect(within(row(/Example USD card/)).getByText("Not in the CAD view")).toBeInTheDocument();
    expect(within(screen.getByText("Card utilization").parentElement as HTMLElement).getByText("16%")).toBeInTheDocument();
  });

  it("groups by institution on request", async () => {
    renderPage();
    await screen.findByRole("region", { name: "Cash" });

    fireEvent.click(screen.getByRole("button", { name: "Institution" }));

    expect(screen.getByRole("button", { name: "Institution" })).toHaveAttribute("aria-pressed", "true");
    const bank = screen.getByRole("region", { name: "Example Bank" });
    expect(within(bank).getByText("Example Bank · Car loan")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Sample Credit Union" })).toBeInTheDocument();
  });

  it("hides utilization and amounts in privacy mode", async () => {
    localStorage.setItem("canopy.privacyMode", "true");
    renderPage();
    await screen.findByRole("region", { name: "Cash" });

    expect(screen.queryByRole("meter")).not.toBeInTheDocument();
    expect(screen.queryByText("25% used")).not.toBeInTheDocument();
    expect(screen.queryByText(/4,200/)).not.toBeInTheDocument();
  });

  it("explains how to start when there are no accounts", async () => {
    renderPage({ ...response, accounts: [] });
    expect(await screen.findByText("No accounts yet")).toBeInTheDocument();
  });

  it("has no detectable accessibility violations", async () => {
    const { container } = renderPage();
    await screen.findByRole("region", { name: "Cash" });
    expect(await axe(container)).toHaveNoViolations();
  });
});
