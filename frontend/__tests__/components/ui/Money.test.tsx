import React from "react";
import { act, render, screen } from "@testing-library/react";

import { Delta, Money } from "@/components/ui/Money";
import { MetricCard } from "@/components/ui/MetricCard";

const PRIVACY_KEY = "canopy.privacyMode";

beforeEach(() => {
  window.localStorage.clear();
});

describe("Money", () => {
  it("formats in en-CA with tabular figures", () => {
    render(<Money value={1234.5} />);
    const el = screen.getByText("$1,234.50");
    expect(el).toHaveClass("num");
  });

  it("parses Decimal strings from the API and shows other currencies explicitly", () => {
    render(<Money value="98.10" currency="USD" />);
    expect(screen.getByText("US$98.10")).toBeInTheDocument();
  });

  it("shows a placeholder, never $0.00, when the value is missing", () => {
    render(<Money value={null} />);
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.queryByText("$0.00")).not.toBeInTheDocument();
  });

  it("signs and colours gains and losses when asked", () => {
    const { rerender } = render(<Money value={50} signed tone="auto" />);
    expect(screen.getByText("+$50.00")).toHaveClass("text-positive");
    rerender(<Money value={-50} signed tone="auto" />);
    expect(screen.getByText("-$50.00")).toHaveClass("text-negative");
  });

  it("masks the amount and drops the colour in privacy mode", async () => {
    window.localStorage.setItem(PRIVACY_KEY, "true");
    await act(async () => {
      render(<Money value={-50} tone="auto" />);
    });
    const masked = screen.getByText(/\*{6,}/);
    expect(masked).not.toHaveClass("text-negative");
    expect(screen.queryByText(/50/)).not.toBeInTheDocument();
  });
});

describe("Delta", () => {
  it("shows a signed amount and percent with direction for screen readers", () => {
    render(<Delta amount={120} percent={4.2} />);
    expect(screen.getByText("+$120.00")).toBeInTheDocument();
    expect(screen.getByText("+4.20%")).toBeInTheDocument();
    expect(screen.getByText("up")).toHaveClass("sr-only");
  });

  it("treats increases as bad when inverted (debt, spending)", () => {
    const { container } = render(<Delta amount={80} invert />);
    expect(container.firstChild).toHaveClass("text-negative");
  });

  it("renders nothing without data", () => {
    const { container } = render(<Delta amount={null} percent={undefined} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("MetricCard", () => {
  it("renders as a drill-through link when given an href", () => {
    render(<MetricCard label="Cash" value={<Money value={10} />} href="/accounts" hint="as of today" />);
    const link = screen.getByRole("link");
    expect(link).toHaveAttribute("href", "/accounts");
    expect(link).toHaveTextContent("Cash");
    expect(link).toHaveTextContent("as of today");
  });
});
