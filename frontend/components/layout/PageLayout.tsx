import { useState, useEffect, useCallback } from "react";
import Head from "next/head";
import Sidebar from "./Sidebar";
import MobileNav from "./MobileNav";
import CommandPalette from "../CommandPalette";
import { FloatingAssistant } from "../FloatingAssistant";
import { cn } from "@/utils/cn";

const SIDEBAR_COLLAPSED_KEY = "sidebar-collapsed";

interface PageLayoutProps {
  children: React.ReactNode;
  title?: string;
  description?: string;
  className?: string;
  fullWidth?: boolean;
}

export default function PageLayout({
  children,
  title = "Canopy",
  description,
  className,
  fullWidth = false,
}: PageLayoutProps) {
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [isCommandPaletteOpen, setIsCommandPaletteOpen] = useState(false);
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);

  // The layout owns the collapsed state and passes it to the sidebar, so the
  // content offset and the sidebar width always agree.
  useEffect(() => {
    try {
      setIsSidebarCollapsed(localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "true");
    } catch {
      // Storage unavailable: keep the expanded default.
    }
  }, []);

  const toggleSidebar = useCallback(() => {
    setIsSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(SIDEBAR_COLLAPSED_KEY, String(next));
      } catch {
        // In-memory toggle still works.
      }
      return next;
    });
  }, []);

  const handleCommandPaletteOpen = useCallback(() => {
    setIsCommandPaletteOpen(true);
  }, []);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        setIsCommandPaletteOpen(true);
      }
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, []);

  const pageTitle = title === "Canopy" ? title : `${title} - Canopy`;

  return (
    <>
      <Head>
        <title>{pageTitle}</title>
        {description && <meta name="description" content={description} />}
        <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
      </Head>

      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[60] focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm focus:text-ink focus:shadow-md"
      >
        Skip to content
      </a>
      <div className="min-h-screen bg-canvas">
        {/* Sidebar - Hidden on mobile */}
        <div className="hidden lg:block">
          <Sidebar
            collapsed={isSidebarCollapsed}
            onToggleCollapsed={toggleSidebar}
            onCommandPaletteOpen={handleCommandPaletteOpen}
            onAssistantOpen={() => setAssistantOpen(true)}
          />
        </div>

        {/* Main Content */}
        <main
          id="main-content"
          className={cn(
            "min-h-screen transition-[padding] duration-200",
            "pb-24 lg:pb-0",
            isSidebarCollapsed ? "lg:pl-[var(--sidebar-collapsed)]" : "lg:pl-[var(--sidebar-width)]",
            className
          )}
        >
          <div
            className={cn(
              "px-4 py-5 sm:px-6 lg:px-10 lg:py-8",
              !fullWidth && "mx-auto max-w-7xl"
            )}
          >
            {children}
          </div>
        </main>

        {/* Mobile Navigation */}
        <MobileNav onAssistantOpen={() => setAssistantOpen(true)} />

        {/* Command Palette */}
        <CommandPalette
          isOpen={isCommandPaletteOpen}
          onClose={() => setIsCommandPaletteOpen(false)}
        />

        {/* Floating AI Assistant */}
        <FloatingAssistant isOpen={assistantOpen} setIsOpen={setAssistantOpen} />
      </div>
    </>
  );
}

interface PageHeaderProps {
  title: string;
  description?: string;
  actions?: React.ReactNode;
  className?: string;
}

export function PageHeader({
  title,
  description,
  actions,
  className,
}: PageHeaderProps) {
  return (
    <div className={cn("mb-6 lg:mb-8", className)}>
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-ink lg:text-[28px]">
            {title}
          </h1>
          {description && (
            <p className="mt-1 max-w-2xl text-sm text-ink-muted sm:text-[15px]">
              {description}
            </p>
          )}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </div>
  );
}
