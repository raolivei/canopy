import { format } from "date-fns";

import {
  type Account,
  accountHref,
  accountMeta,
  cardUtilization,
  formatAccountDate,
  formatAccountTimestamp,
  groupByInstitution,
  groupByType,
  netInView,
  utilizationLevel,
} from "@/utils/accounts";

// Synthetic accounts: no real names, numbers or balances.
const chequing: Account = { id: "asset:1", name: "Everyday chequing", kind: "checking", balance: 4200, currency: "CAD", institution: "Example Bank" };
const usdChequing: Account = { id: "asset:2", name: "US dollar account", kind: "checking", balance: 1000, currency: "USD" };
const visa: Account = { id: "liability:3", name: "Example Visa", kind: "credit", balance: 1250, currency: "CAD", credit_limit: 5000, institution: "Example Bank" };
const overpaid: Account = { id: "liability:4", name: "Example Mastercard", kind: "credit", balance: -20, currency: "CAD", credit_limit: 3000 };
const usdCard: Account = { id: "liability:5", name: "Example USD card", kind: "credit", balance: 600, currency: "USD", credit_limit: 2000 };
const noLimit: Account = { id: "liability:6", name: "Store card", kind: "credit", balance: 90, currency: "CAD" };
const loc: Account = { id: "liability:7", name: "Line of credit", kind: "line_of_credit", balance: 800, currency: "CAD", credit_limit: 10000, institution: "Example Bank" };
const loan: Account = { id: "liability:8", name: "Car loan", kind: "loan", balance: 14500, currency: "CAD", institution: "Example Bank" };

describe("cardUtilization", () => {
  it("counts only the view's currency, floors credit balances and skips cards without a limit", () => {
    expect(cardUtilization([visa, overpaid, usdCard, noLimit, loc], "CAD", 1.4)).toEqual({
      owed: 1250,
      limit: 8000,
      ratio: 1250 / 8000,
      cards: 2,
    });
  });

  it("converts balances and limits with the same rate in combined views", () => {
    const u = cardUtilization([visa, overpaid, usdCard], "COMBINED_CAD", 1.4);
    expect(u?.owed).toBeCloseTo(1250 + 600 * 1.4);
    expect(u?.limit).toBeCloseTo(5000 + 3000 + 2000 * 1.4);
    expect(u?.cards).toBe(3);
  });

  it("is null when no card has a limit", () => {
    expect(cardUtilization([noLimit, chequing], "COMBINED_CAD", 1.4)).toBeNull();
  });
});

describe("utilizationLevel", () => {
  it("is high above 30 % and full at the limit", () => {
    expect(utilizationLevel(0.3)).toBe("ok");
    expect(utilizationLevel(0.31)).toBe("high");
    expect(utilizationLevel(1)).toBe("full");
    expect(utilizationLevel(1.1)).toBe("full");
  });
});

describe("grouping", () => {
  it("groups by type with lines of credit next to cards and no empty sections", () => {
    const sections = groupByType([loc, chequing, visa]);
    expect(sections.map((s) => s.title)).toEqual(["Cash", "Credit cards & lines of credit"]);
    expect(sections[1].accounts.map((a) => a.name)).toEqual(["Example Visa", "Line of credit"]);
  });

  it("groups by institution with cash first and unnamed institutions last", () => {
    const sections = groupByInstitution([loan, usdChequing, visa, chequing]);
    expect(sections.map((s) => s.title)).toEqual(["Example Bank", "Other institution"]);
    expect(sections[0].accounts.map((a) => a.name)).toEqual(["Everyday chequing", "Example Visa", "Car loan"]);
    expect(sections[0].totalKind).toBe("net");
  });

  it("nets cash against what is owed", () => {
    expect(netInView([chequing, visa, loan], "CAD", 1.4)).toBe(4200 - 1250 - 14500);
  });
});

describe("accountHref and formatAccountDate", () => {
  it("links to the account's detail page", () => {
    expect(accountHref(visa)).toBe("/accounts/liability/3");
    expect(accountHref(chequing)).toBe("/accounts/asset/1");
  });

  it("shows the year only outside the current one and keeps the calendar date", () => {
    const today = new Date(2026, 11, 6);
    expect(formatAccountDate("2026-11-30", today)).toBe("Nov 30");
    expect(formatAccountDate("2025-11-30", today)).toBe("Nov 30, 2025");
    expect(formatAccountDate("2026-11-15T00:00:00Z", today)).toBe("Nov 15");
  });

  it("reads a timestamp without a zone as UTC and shows its local date", () => {
    const today = new Date(2026, 11, 6);
    const local = format(new Date(Date.UTC(2026, 11, 7, 3, 10)), "MMM d");
    expect(formatAccountTimestamp("2026-12-07T03:10:00", today)).toBe(local);
    expect(formatAccountTimestamp("2026-12-07T03:10:00Z", today)).toBe(local);
    expect(formatAccountTimestamp("2026-12-07T03:10:00+00:00", today)).toBe(local);
  });
});

describe("accountMeta", () => {
  it("leaves out the last four digits when the name already shows them", () => {
    const card = { name: "Example Visa ****8813", institution: "Example Bank", last4: "8813", kind: "credit" as const };
    expect(accountMeta(card, true)).toBe("Example Bank · Credit card");
    expect(accountMeta({ ...card, name: "Travel card" }, false)).toBe("Example Bank · •••• 8813");
    expect(accountMeta({ ...loan, liability_type: "car_loan" }, true)).toBe("Example Bank · Car loan");
  });
});
