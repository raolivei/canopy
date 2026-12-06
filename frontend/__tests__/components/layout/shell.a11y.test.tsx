import React from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { axe, toHaveNoViolations } from "jest-axe";

import PageLayout, { PageHeader } from "@/components/layout/PageLayout";
import Sidebar from "@/components/layout/Sidebar";
import MobileNav from "@/components/layout/MobileNav";
import { MetricCard, Money, PageHero } from "@/components/ui";

expect.extend(toHaveNoViolations);

jest.mock("next/router", () => ({
  useRouter: () => ({ pathname: "/accounts", push: jest.fn(), replace: jest.fn(), query: {} }),
}));

// The floating assistant talks to the API; it isn't part of the shell under test.
jest.mock("@/components/FloatingAssistant", () => ({ FloatingAssistant: () => null }));

beforeEach(() => {
  window.localStorage.clear();
});

describe("App shell accessibility", () => {
  it("sidebar (expanded and collapsed) has no axe violations and marks the current page", async () => {
    const { container, rerender } = render(<Sidebar collapsed={false} onToggleCollapsed={jest.fn()} />);
    expect(screen.getByRole("link", { name: /Accounts/ })).toHaveAttribute("aria-current", "page");
    expect(await axe(container)).toHaveNoViolations();

    rerender(<Sidebar collapsed onToggleCollapsed={jest.fn()} />);
    // Collapsed links keep their accessible names.
    expect(screen.getByRole("link", { name: "Investments" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("mobile bar and More sheet have no axe violations", async () => {
    const { container } = render(<MobileNav />);
    expect(await axe(container)).toHaveNoViolations();
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    expect(await axe(document.body)).toHaveNoViolations();
  });

  it("page layout with hero and metric cards has no axe violations", async () => {
    let container!: HTMLElement;
    await act(async () => {
      ({ container } = render(
        <PageLayout title="Accounts">
          <PageHeader title="Accounts" description="Every balance in one place" />
          <PageHero label="Net worth" value={<Money value={123456.78} />} hint="As of today" />
          <MetricCard label="Cash" value={<Money value={1000} />} href="/accounts" />
        </PageLayout>,
      ));
    });
    expect(screen.getByRole("link", { name: "Skip to content" })).toHaveAttribute("href", "#main-content");
    expect(container.querySelector("main#main-content")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("remembers the collapsed sidebar", async () => {
    window.localStorage.setItem("sidebar-collapsed", "true");
    await act(async () => {
      render(
        <PageLayout>
          <p>content</p>
        </PageLayout>,
      );
    });
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Expand sidebar" }));
    expect(window.localStorage.getItem("sidebar-collapsed")).toBe("false");
  });
});
