/**
 * Light / dark / system theme, persisted and shared by every toggle.
 *
 * The preference lives in ``localStorage`` under ``canopy.theme``. The
 * no-flash script in ``pages/_document.tsx`` applies it before first paint
 * (it mirrors ``resolveTheme`` below), so a reload no longer drops dark mode.
 * Older builds stored ``darkMode = "true" | "false"``; that is read once and
 * migrated.
 *
 * Changes are broadcast with a custom event so the sidebar, the settings page,
 * the command palette and charts stay in sync.
 */

import { useCallback, useEffect, useState } from "react";

export type ThemePreference = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";

export const THEME_STORAGE_KEY = "canopy.theme";
const LEGACY_STORAGE_KEY = "darkMode";
const EVENT_NAME = "canopy:theme-changed";

function isPreference(value: unknown): value is ThemePreference {
  return value === "light" || value === "dark" || value === "system";
}

export function readThemePreference(): ThemePreference {
  if (typeof window === "undefined") return "system";
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (isPreference(stored)) return stored;
    const legacy = window.localStorage.getItem(LEGACY_STORAGE_KEY);
    if (legacy === "true") return "dark";
    if (legacy === "false") return "light";
  } catch {
    // Storage unavailable (private mode): fall through to the system theme.
  }
  return "system";
}

function systemPrefersDark(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

export function resolveTheme(preference: ThemePreference): ResolvedTheme {
  if (preference === "system") return systemPrefersDark() ? "dark" : "light";
  return preference;
}

function applyTheme(resolved: ResolvedTheme) {
  const root = document.documentElement;
  root.classList.toggle("dark", resolved === "dark");
  root.style.colorScheme = resolved;
}

export function useTheme(): {
  theme: ThemePreference;
  resolvedTheme: ResolvedTheme;
  setTheme: (next: ThemePreference) => void;
  toggleTheme: () => void;
  hydrated: boolean;
} {
  const [theme, setThemeState] = useState<ThemePreference>("system");
  const [resolvedTheme, setResolvedTheme] = useState<ResolvedTheme>("light");
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    const sync = () => {
      const preference = readThemePreference();
      const resolved = resolveTheme(preference);
      setThemeState(preference);
      setResolvedTheme(resolved);
      applyTheme(resolved);
    };
    sync();
    setHydrated(true);

    const onStorage = (e: StorageEvent) => {
      if (e.key === THEME_STORAGE_KEY) sync();
    };
    window.addEventListener(EVENT_NAME, sync);
    window.addEventListener("storage", onStorage);

    const media =
      typeof window.matchMedia === "function" ? window.matchMedia("(prefers-color-scheme: dark)") : null;
    media?.addEventListener?.("change", sync);

    return () => {
      window.removeEventListener(EVENT_NAME, sync);
      window.removeEventListener("storage", onStorage);
      media?.removeEventListener?.("change", sync);
    };
  }, []);

  const setTheme = useCallback((next: ThemePreference) => {
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, next);
      window.localStorage.removeItem(LEGACY_STORAGE_KEY);
    } catch {
      // In-memory change still applies below.
    }
    const resolved = resolveTheme(next);
    setThemeState(next);
    setResolvedTheme(resolved);
    applyTheme(resolved);
    window.dispatchEvent(new CustomEvent(EVENT_NAME));
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme(resolveTheme(readThemePreference()) === "dark" ? "light" : "dark");
  }, [setTheme]);

  return { theme, resolvedTheme, setTheme, toggleTheme, hydrated };
}

/**
 * Inline script for ``_document``: applies the stored theme before React
 * hydrates. Keep it in step with ``readThemePreference`` / ``resolveTheme``.
 */
export const THEME_BOOTSTRAP_SCRIPT = `(function(){try{var s=localStorage.getItem("${THEME_STORAGE_KEY}");if(s!=="light"&&s!=="dark"&&s!=="system"){var l=localStorage.getItem("${LEGACY_STORAGE_KEY}");s=l==="true"?"dark":l==="false"?"light":"system";}var d=s==="dark"||(s==="system"&&window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches);var r=document.documentElement;if(d){r.classList.add("dark");}else{r.classList.remove("dark");}r.style.colorScheme=d?"dark":"light";}catch(e){}})();`;
