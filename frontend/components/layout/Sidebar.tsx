import { useEffect } from "react";
import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/router";
import { ChevronsLeft, ChevronsRight, Eye, EyeOff, MessageCircle, Moon, Search, Sun } from "lucide-react";

import { cn } from "@/utils/cn";
import { usePrivacyMode } from "@/hooks/usePrivacyMode";
import { useTheme } from "@/hooks/useTheme";
import {
  useWorkspace,
  workspaceForPath,
  workspaceHome,
  workspaceRequiredByPath,
  type Workspace,
} from "@/hooks/useWorkspace";
import { navItemIsActive, sectionsFor } from "./navigation";
import { WorkspaceSwitch } from "./WorkspaceSwitch";

interface SidebarProps {
  collapsed?: boolean;
  onToggleCollapsed?: () => void;
  onAssistantOpen?: () => void;
  onCommandPaletteOpen?: () => void;
}

const footerButton =
  "flex w-full items-center gap-3 rounded-md px-2.5 py-2 text-sm font-medium text-ink-muted transition-colors hover:bg-muted hover:text-ink";

export default function Sidebar({ collapsed = false, onToggleCollapsed, onCommandPaletteOpen, onAssistantOpen }: SidebarProps) {
  const router = useRouter();
  const { privacyMode, togglePrivacyMode, hydrated: privacyHydrated } = usePrivacyMode();
  const { resolvedTheme, toggleTheme, hydrated: themeHydrated } = useTheme();
  const { workspace, setWorkspace, hydrated: workspaceHydrated } = useWorkspace();

  // The route decides the workspace, once per navigation. Reacting to the
  // selection itself would undo a switch before its navigation has landed.
  useEffect(() => {
    if (!workspaceHydrated) return;
    const required = workspaceRequiredByPath(router.pathname);
    if (required) setWorkspace(required);
  }, [router.pathname, workspaceHydrated, setWorkspace]);

  const changeWorkspace = (next: Workspace) => {
    if (next === workspace) return;
    setWorkspace(next);
    if (workspaceForPath(router.pathname) !== next) {
      router.push(workspaceHome(next));
    }
  };

  const hidden = privacyHydrated && privacyMode;
  const dark = themeHydrated && resolvedTheme === "dark";

  return (
    <aside
      aria-label="Sidebar"
      className={cn(
        "fixed left-0 top-0 z-40 flex h-full flex-col border-r border-line bg-surface",
        "transition-[width] duration-200 ease-smooth",
        collapsed ? "w-sidebar-collapsed" : "w-sidebar",
      )}
    >
      {/* Brand */}
      <div className={cn("flex h-[76px] items-center px-4", collapsed ? "justify-center" : "justify-between")}>
        <Link
          href="/"
          aria-label="Canopy home"
          className="flex items-center gap-2.5 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
        >
          <Image src="/brand/canopy-icon.svg" alt="" width={34} height={34} className="h-[34px] w-[34px]" />
          {!collapsed && <span className="text-[22px] font-bold tracking-[-0.045em] text-ink">Canopy</span>}
        </Link>
        {!collapsed && onToggleCollapsed && (
          <button
            type="button"
            onClick={onToggleCollapsed}
            className="rounded-md p-1.5 text-ink-subtle transition-colors hover:bg-muted hover:text-ink"
            aria-label="Collapse sidebar"
            title="Collapse sidebar"
          >
            <ChevronsLeft className="h-4 w-4" />
          </button>
        )}
      </div>

      {/* Workspace + search */}
      <div className="space-y-2 px-3 pb-2">
        <WorkspaceSwitch workspace={workspace} onChange={changeWorkspace} collapsed={collapsed} />
        {onCommandPaletteOpen && (
          <button
            type="button"
            onClick={onCommandPaletteOpen}
            aria-label="Search and commands"
            className={cn(
              "flex w-full items-center gap-2 rounded-md border border-line px-2.5 py-1.5 text-sm text-ink-subtle",
              "transition-colors hover:border-line-strong hover:text-ink-muted",
              collapsed && "justify-center",
            )}
          >
            <Search className="h-4 w-4 shrink-0" />
            {!collapsed && (
              <>
                <span className="flex-1 text-left">Search</span>
                <kbd className="rounded border border-line bg-muted px-1.5 py-0.5 font-sans text-[11px] text-ink-subtle">
                  ⌘K
                </kbd>
              </>
            )}
          </button>
        )}
      </div>

      {/* Navigation */}
      <nav aria-label={`${workspace === "tax" ? "Tax" : "Wallet"} navigation`} className="flex-1 overflow-y-auto px-3 py-2">
        {sectionsFor(workspace).map((section, index) => (
          <div key={section.title ?? `section-${index}`} className={cn(index > 0 && "mt-5")}>
            {section.title &&
              (collapsed ? (
                <div className="mx-2 mb-2 border-t border-line" aria-hidden="true" />
              ) : (
                <p className="mb-1 px-2.5 text-[11px] font-semibold uppercase tracking-[0.09em] text-ink-subtle">
                  {section.title}
                </p>
              ))}
            <ul className="space-y-0.5">
              {section.items.map((item) => {
                const active = navItemIsActive(router.pathname, item.href);
                const Icon = item.icon;
                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      aria-current={active ? "page" : undefined}
                      title={collapsed ? item.name : undefined}
                      className={cn(
                        "group flex items-center gap-3 rounded-md px-2.5 py-2 text-sm font-medium transition-colors",
                        collapsed && "justify-center",
                        active ? "bg-brand-soft font-semibold text-brand-strong" : "text-ink-muted hover:bg-muted hover:text-ink",
                      )}
                    >
                      <Icon
                        className={cn(
                          "h-[18px] w-[18px] shrink-0",
                          active ? "text-brand" : "text-ink-subtle group-hover:text-ink-muted",
                        )}
                        aria-hidden="true"
                      />
                      {collapsed ? <span className="sr-only">{item.name}</span> : <span className="truncate">{item.name}</span>}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      {/* Preferences */}
      <div className="space-y-0.5 border-t border-line px-3 py-3">
        {onAssistantOpen && (
          <button
            type="button"
            onClick={onAssistantOpen}
            title="Ask Canopy"
            className={cn(footerButton, "text-brand", collapsed && "justify-center")}
          >
            <MessageCircle className="h-[18px] w-[18px] shrink-0" aria-hidden="true" />
            <span className={cn(collapsed && "sr-only")}>Ask Canopy</span>
          </button>
        )}
        <button
          type="button"
          onClick={togglePrivacyMode}
          aria-pressed={hidden}
          className={cn(footerButton, collapsed && "justify-center", hidden && "text-brand-strong")}
          title={hidden ? "Show amounts" : "Hide amounts"}
        >
          {hidden ? <EyeOff className="h-[18px] w-[18px] shrink-0" /> : <Eye className="h-[18px] w-[18px] shrink-0" />}
          <span className={cn(collapsed && "sr-only")}>{hidden ? "Show amounts" : "Hide amounts"}</span>
        </button>
        <button
          type="button"
          onClick={toggleTheme}
          className={cn(footerButton, collapsed && "justify-center")}
          title={dark ? "Light mode" : "Dark mode"}
        >
          {dark ? <Sun className="h-[18px] w-[18px] shrink-0" /> : <Moon className="h-[18px] w-[18px] shrink-0" />}
          <span className={cn(collapsed && "sr-only")}>{dark ? "Light mode" : "Dark mode"}</span>
        </button>
        {collapsed && onToggleCollapsed && (
          <button
            type="button"
            onClick={onToggleCollapsed}
            className={cn(footerButton, "justify-center")}
            aria-label="Expand sidebar"
            title="Expand sidebar"
          >
            <ChevronsRight className="h-[18px] w-[18px]" />
          </button>
        )}
      </div>
    </aside>
  );
}
