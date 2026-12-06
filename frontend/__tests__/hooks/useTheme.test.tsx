import { act, renderHook } from "@testing-library/react";

import { THEME_BOOTSTRAP_SCRIPT, THEME_STORAGE_KEY, useTheme } from "@/hooks/useTheme";

function mockSystemDark(dark: boolean) {
  window.matchMedia = jest.fn().mockImplementation((query: string) => ({
    matches: dark && query.includes("dark"),
    media: query,
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
  })) as unknown as typeof window.matchMedia;
}

beforeEach(() => {
  window.localStorage.clear();
  document.documentElement.classList.remove("dark");
  mockSystemDark(false);
});

describe("useTheme", () => {
  it("persists an explicit choice and applies it to <html>", () => {
    const { result } = renderHook(() => useTheme());
    act(() => result.current.setTheme("dark"));

    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
    expect(document.documentElement).toHaveClass("dark");
    expect(result.current.resolvedTheme).toBe("dark");

    act(() => result.current.toggleTheme());
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");
    expect(document.documentElement).not.toHaveClass("dark");
  });

  it("migrates the legacy darkMode flag", () => {
    window.localStorage.setItem("darkMode", "true");
    const { result } = renderHook(() => useTheme());
    expect(result.current.theme).toBe("dark");
    expect(document.documentElement).toHaveClass("dark");

    act(() => result.current.setTheme("system"));
    expect(window.localStorage.getItem("darkMode")).toBeNull();
  });

  it("follows the device when set to system", () => {
    mockSystemDark(true);
    window.localStorage.setItem(THEME_STORAGE_KEY, "system");
    const { result } = renderHook(() => useTheme());
    expect(result.current.theme).toBe("system");
    expect(result.current.resolvedTheme).toBe("dark");
  });

  it("keeps two consumers in sync", () => {
    const a = renderHook(() => useTheme());
    const b = renderHook(() => useTheme());
    act(() => a.result.current.setTheme("dark"));
    expect(b.result.current.resolvedTheme).toBe("dark");
  });
});

describe("theme bootstrap script", () => {
  it("applies the saved theme before React runs (no flash after reload)", () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, "dark");
    // eslint-disable-next-line no-new-func
    new Function(THEME_BOOTSTRAP_SCRIPT)();
    expect(document.documentElement).toHaveClass("dark");

    window.localStorage.setItem(THEME_STORAGE_KEY, "light");
    new Function(THEME_BOOTSTRAP_SCRIPT)();
    expect(document.documentElement).not.toHaveClass("dark");
  });

  it("honours the legacy flag too", () => {
    window.localStorage.setItem("darkMode", "true");
    new Function(THEME_BOOTSTRAP_SCRIPT)();
    expect(document.documentElement).toHaveClass("dark");
  });
});
