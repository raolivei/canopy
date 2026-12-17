import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/router";
import { Eye, EyeOff, Menu, MessageCircle, Moon, Sun, X } from "lucide-react";

import { cn } from "@/utils/cn";
import { usePrivacyMode } from "@/hooks/usePrivacyMode";
import { useTheme } from "@/hooks/useTheme";
import { useWorkspace, workspaceForPath, workspaceHome, type Workspace } from "@/hooks/useWorkspace";
import { mobileMoreSectionsFor, mobilePrimaryFor, navItemIsActive } from "./navigation";
import { WorkspaceSwitch } from "./WorkspaceSwitch";

export default function MobileNav({ onAssistantOpen }: { onAssistantOpen?: () => void }) {
  const router = useRouter();
  const { workspace, setWorkspace } = useWorkspace();
  const { privacyMode, togglePrivacyMode } = usePrivacyMode();
  const { resolvedTheme, toggleTheme } = useTheme();
  const [moreOpen, setMoreOpen] = useState(false);
  const sheetRef = useRef<HTMLDivElement>(null);
  const moreButtonRef = useRef<HTMLButtonElement>(null);

  const primary = mobilePrimaryFor(workspace);
  const moreSections = mobileMoreSectionsFor(workspace);
  const moreActive = moreSections.some((s) => s.items.some((item) => navItemIsActive(router.pathname, item.href)));

  // Close the sheet after any navigation.
  useEffect(() => {
    setMoreOpen(false);
  }, [router.pathname]);

  useEffect(() => {
    if (!moreOpen) return;
    sheetRef.current?.querySelector<HTMLElement>("a, button")?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMoreOpen(false);
        moreButtonRef.current?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [moreOpen]);

  const changeWorkspace = (next: Workspace) => {
    if (next === workspace) return;
    setWorkspace(next);
    if (workspaceForPath(router.pathname) !== next) router.push(workspaceHome(next));
  };

  const tab = "flex h-full w-full flex-col items-center justify-center gap-1 text-[11px] font-medium transition-colors";

  return (
    <>
      {moreOpen && (
        <div className="fixed inset-0 z-[60] lg:hidden">
          <button
            type="button"
            aria-label="Close menu"
            className="absolute inset-0 bg-ink/30 backdrop-blur-[2px]"
            onClick={() => setMoreOpen(false)}
          />
          <div
            ref={sheetRef}
            role="dialog"
            aria-modal="true"
            aria-label="More"
            className="safe-area-pb absolute inset-x-0 bottom-0 max-h-[85vh] overflow-y-auto rounded-t-2xl border-t border-line bg-surface px-4 pb-6 pt-3 shadow-xl"
          >
            <div className="mb-3 flex items-center justify-between">
              <p className="text-sm font-semibold text-ink">More</p>
              <button
                type="button"
                onClick={() => setMoreOpen(false)}
                className="rounded-md p-1.5 text-ink-subtle hover:bg-muted hover:text-ink"
                aria-label="Close"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <WorkspaceSwitch workspace={workspace} onChange={changeWorkspace} className="mb-4" />

            {onAssistantOpen && (
              <button
                type="button"
                onClick={() => {
                  setMoreOpen(false);
                  onAssistantOpen();
                }}
                className="mb-4 flex min-h-11 w-full items-center gap-2 rounded-lg bg-brand-soft px-3 text-sm font-semibold text-brand-strong"
              >
                <MessageCircle className="h-4 w-4" aria-hidden="true" /> Ask Canopy
              </button>
            )}
            {moreSections.map((section) => (
              <div key={section.title ?? "pages"} className="mb-4">
                {section.title && (
                  <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-subtle">
                    {section.title}
                  </p>
                )}
                <ul className="grid grid-cols-2 gap-2">
                  {section.items.map((item) => {
                    const active = navItemIsActive(router.pathname, item.href);
                    const Icon = item.icon;
                    return (
                      <li key={item.href}>
                        <Link
                          href={item.href}
                          aria-current={active ? "page" : undefined}
                          className={cn(
                            "flex items-center gap-2.5 rounded-lg border px-3 py-2.5 text-sm font-medium transition-colors",
                            active
                              ? "border-brand/30 bg-brand-soft text-brand-strong"
                              : "border-line text-ink-muted hover:bg-muted hover:text-ink",
                          )}
                        >
                          <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                          <span className="truncate">{item.name}</span>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}

            <div className="grid grid-cols-2 gap-2 border-t border-line pt-4">
              <button
                type="button"
                onClick={togglePrivacyMode}
                aria-pressed={privacyMode}
                className="flex items-center gap-2.5 rounded-lg border border-line px-3 py-2.5 text-sm font-medium text-ink-muted hover:bg-muted hover:text-ink"
              >
                {privacyMode ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                {privacyMode ? "Show amounts" : "Hide amounts"}
              </button>
              <button
                type="button"
                onClick={toggleTheme}
                className="flex items-center gap-2.5 rounded-lg border border-line px-3 py-2.5 text-sm font-medium text-ink-muted hover:bg-muted hover:text-ink"
              >
                {resolvedTheme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
                {resolvedTheme === "dark" ? "Light mode" : "Dark mode"}
              </button>
            </div>
          </div>
        </div>
      )}

      <nav
        aria-label={`${workspace === "tax" ? "Tax" : "Wallet"} shortcuts`}
        className="safe-area-pb fixed bottom-0 left-0 right-0 z-40 border-t border-line bg-surface/95 backdrop-blur lg:hidden"
      >
        <div className="flex h-16 items-center justify-around">
          {primary.map((item) => {
            const active = navItemIsActive(router.pathname, item.href);
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={cn(tab, active ? "text-brand" : "text-ink-subtle hover:text-ink-muted")}
              >
                <Icon className="h-5 w-5" aria-hidden="true" />
                <span>{item.shortName ?? item.name}</span>
              </Link>
            );
          })}
          <button
            ref={moreButtonRef}
            type="button"
            onClick={() => setMoreOpen(true)}
            aria-haspopup="dialog"
            aria-expanded={moreOpen}
            className={cn(tab, moreActive ? "text-brand" : "text-ink-subtle hover:text-ink-muted")}
          >
            <Menu className="h-5 w-5" aria-hidden="true" />
            <span>More</span>
          </button>
        </div>
      </nav>
    </>
  );
}
