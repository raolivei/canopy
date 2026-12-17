import React from "react";
import { render, screen } from "@testing-library/react";

import CommandPalette from "@/components/CommandPalette";
import {
  mobileMoreSectionsFor,
  mobilePrimaryFor,
  navItemIsActive,
  navigationFor,
  sectionsFor,
} from "@/components/layout/navigation";

jest.mock("next/router", () => ({
  useRouter: () => ({ pathname: "/", push: jest.fn(), replace: jest.fn(), query: {} }),
}));

jest.mock("framer-motion", () => {
  const React = require("react");
  const passthrough = (tag: string) =>
    React.forwardRef(function Motion({ children, initial, animate, exit, transition, ...rest }: any, ref: any) {
      return React.createElement(tag, { ...rest, ref }, children);
    });
  return {
    motion: { div: passthrough("div") },
    AnimatePresence: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  };
});

const workspaces = ["wallet", "tax"] as const;

describe("navigation parity", () => {
  it.each(workspaces)("every %s page is reachable on mobile (bar or More sheet)", (workspace) => {
    const onMobile = new Set([
      ...mobilePrimaryFor(workspace).map((i) => i.href),
      ...mobileMoreSectionsFor(workspace).flatMap((s) => s.items.map((i) => i.href)),
    ]);
    for (const item of navigationFor(workspace)) {
      expect(onMobile).toContain(item.href);
    }
  });

  it.each(workspaces)("the %s More sheet never repeats a bar shortcut", (workspace) => {
    const bar = new Set(mobilePrimaryFor(workspace).map((i) => i.href));
    for (const section of mobileMoreSectionsFor(workspace)) {
      for (const item of section.items) expect(bar).not.toContain(item.href);
    }
  });

  it("has no duplicate pages within a workspace", () => {
    for (const workspace of workspaces) {
      const hrefs = navigationFor(workspace).map((i) => i.href);
      expect(new Set(hrefs).size).toBe(hrefs.length);
    }
  });

  it("lists every page in the command palette", () => {
    render(<CommandPalette isOpen onClose={jest.fn()} />);
    const titles = screen.getAllByRole("button").map((b) => b.textContent ?? "");
    for (const workspace of workspaces) {
      for (const item of navigationFor(workspace)) {
        expect(titles.some((t) => t.startsWith(item.name))).toBe(true);
      }
    }
  });

  it("labels sections after the first", () => {
    const [first, ...rest] = sectionsFor("wallet");
    expect(first.title).toBeUndefined();
    rest.forEach((section) => expect(section.title).toBeTruthy());
  });
});

describe("navItemIsActive", () => {
  it.each([
    ["/", "/", true],
    ["/accounts", "/", false],
    ["/investments", "/investments", true],
    ["/investments/XYZ.TO", "/investments", true],
    ["/portfolio/wealthsimple-import", "/investments", false],
    ["/portfolio/wealthsimple-import", "/import", true],
    ["/settings/integrations", "/settings", false],
    ["/settings/integrations", "/settings/integrations", true],
    ["/budgets", "/budgets", true],
  ])("%s with item %s → %s", (pathname, href, expected) => {
    expect(navItemIsActive(pathname, href)).toBe(expected);
  });
});
