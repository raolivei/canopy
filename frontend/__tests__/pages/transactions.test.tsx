import React from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import TransactionsPage from "@/pages/transactions";

jest.mock("next/router", () => ({
  useRouter: () => ({ pathname: "/transactions", push: jest.fn(), replace: jest.fn(), query: {} }),
}));
jest.mock("@/components/layout/PageLayout", () => ({
  __esModule: true,
  default: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  PageHeader: ({ title, actions }: { title: string; actions?: React.ReactNode }) => (
    <div>
      <h1>{title}</h1>
      {actions}
    </div>
  ),
}));

// Synthetic record: no real data in tests.
const groceries = {
  id: 7,
  description: "Synthetic grocery run",
  amount: -42.5,
  currency: "CAD",
  type: "expense",
  category: "Groceries",
  date: "2026-01-15",
  account: "Everyday chequing",
};

function mockApi() {
  let rows = [groceries];
  const calls: { method: string; url: string }[] = [];
  global.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push({ method, url: url.split("?")[0] });
    if (method === "DELETE") {
      rows = [];
      return { ok: true, status: 200, json: async () => ({ message: "Transaction deleted" }) } as Response;
    }
    return { ok: true, status: 200, json: async () => rows } as Response;
  }) as unknown as typeof fetch;
  return calls;
}

describe("Transactions delete", () => {
  it("confirms in an accessible dialog that names what will be removed", async () => {
    const calls = mockApi();
    render(<TransactionsPage />);

    const trigger = await screen.findByRole("button", { name: "Delete transaction: Synthetic grocery run" });
    trigger.focus();
    fireEvent.click(trigger);

    const dialog = screen.getByRole("dialog", { name: "Delete this transaction?" });
    expect(dialog).toHaveFocus();
    expect(dialog).toHaveAccessibleDescription(/no longer count in Cash Flow, Budgets or reports/);
    expect(within(dialog).getByText("Jan 15, 2026")).toBeInTheDocument();
    expect(within(dialog).getByText("Synthetic grocery run")).toBeInTheDocument();
    expect(within(dialog).getByText("Everyday chequing")).toBeInTheDocument();
    expect(within(dialog).getByText("$42.50")).toBeInTheDocument();

    // Escape cancels: nothing is deleted and focus goes back to the row's button.
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);

    fireEvent.click(trigger);
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(calls).toContainEqual({ method: "DELETE", url: "/v1/transactions/7" }));
    expect(await screen.findByText("No transactions yet")).toBeInTheDocument();
  });
});
