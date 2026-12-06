import { formatCurrency, formatCurrencyCompact, formatMoney, getCurrencySymbol } from "@/utils/currency";

describe("formatMoney", () => {
  it("never shows a signed zero", () => {
    expect(formatMoney(-0)).toBe("$0.00");
    expect(formatMoney(-0.001)).toBe("$0.00");
    expect(formatCurrency(-0)).toBe("$0.00");
    expect(formatMoney(0, "CAD", { signed: true })).toBe("$0.00");
    expect(formatMoney(-12.5)).toBe("-$12.50");
  });

  it("shows whole dollars under 1,000 and one decimal above in compact form", () => {
    expect(formatMoney(97.94, "CAD", { compact: true })).toBe("$98");
    expect(formatMoney(1940, "CAD", { compact: true })).toBe("$1.9K");
    expect(formatCurrencyCompact(97.94)).toBe("$98");
    expect(formatCurrencyCompact(-0.2)).toBe("$0");
  });

  it("masks with the same symbol the visible amount uses", () => {
    expect(formatMoney(5, "CAD")).toBe("$5.00");
    expect(formatMoney(5, "CAD", { private: true })).toBe("$**********");
    expect(formatMoney(5, "USD")).toBe("US$5.00");
    expect(formatMoney(5, "USD", { private: true })).toBe("US$**********");
    expect(formatMoney(5, "BRL", { private: true })).toBe("R$**********");
    expect(formatCurrencyCompact(5000, "CAD", { private: true })).toBe("$******");
    expect(getCurrencySymbol("USD")).toBe("US$");
  });
});
