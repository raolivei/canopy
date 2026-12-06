import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { useRouter } from "next/router";
import { createPortal } from "react-dom";
import { Search, Upload, Plus, Moon, Sun, ArrowRight, UploadCloud, Eye, EyeOff } from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";

import { cn } from "@/utils/cn";
import { useTheme } from "@/hooks/useTheme";
import { usePrivacyMode } from "@/hooks/usePrivacyMode";
import { navigationFor } from "@/components/layout/navigation";

interface CommandItem {
  id: string;
  title: string;
  description?: string;
  icon: React.ReactNode;
  category: string;
  action: () => void;
  keywords?: string[];
}

interface CommandPaletteProps {
  isOpen: boolean;
  onClose: () => void;
}

export default function CommandPalette({ isOpen, onClose }: CommandPaletteProps) {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [selectedIndex, setSelectedIndex] = useState(0);
  const { resolvedTheme, toggleTheme } = useTheme();
  const { privacyMode, togglePrivacyMode } = usePrivacyMode();
  // Portal must only mount after hydration to avoid SSR/CSR mismatch.
  const [mounted, setMounted] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setMounted(true);
  }, []);

  const isDark = resolvedTheme === "dark";

  const commands: CommandItem[] = useMemo(() => {
    // Every page from the shared navigation (Wallet first, then Tax-only pages).
    const seen = new Set<string>();
    const pages: CommandItem[] = [];
    for (const [workspace, category] of [
      ["wallet", "Go to"],
      ["tax", "Tax"],
    ] as const) {
      for (const item of navigationFor(workspace)) {
        if (seen.has(item.href)) continue;
        seen.add(item.href);
        const Icon = item.icon;
        pages.push({
          id: `page:${item.href}`,
          title: item.name,
          icon: <Icon className="w-4 h-4" />,
          category,
          action: () => router.push(item.href),
          keywords: item.keywords,
        });
      }
    }

    return [
      ...pages,
      {
        id: "wealthsimple-import",
        title: "Wealthsimple CSV import",
        description: "Drop monthly statements from any Wealthsimple account",
        icon: <UploadCloud className="w-4 h-4" />,
        category: "Import",
        action: () => router.push("/portfolio/wealthsimple-import"),
        keywords: ["wealthsimple", "ws", "csv", "statement", "tfsa", "rrsp", "fhsa", "chequing", "credit"],
      },
      {
        id: "monarch-import",
        title: "Monarch CSV import",
        description: "Backfill historical transactions from Monarch Money",
        icon: <UploadCloud className="w-4 h-4" />,
        category: "Import",
        action: () => router.push("/portfolio/monarch-import"),
        keywords: ["monarch", "money", "csv", "backfill", "historical", "transactions"],
      },
      {
        id: "import-snapshot",
        title: "Import portfolio snapshot",
        description: "CAD snapshot CSV for accounts that don\u2019t auto-sync",
        icon: <Upload className="w-4 h-4" />,
        category: "Import",
        action: () => router.push("/portfolio/import"),
        keywords: ["csv", "review", "snapshot", "portfolio", "cad", "dpsp"],
      },
      {
        id: "add-transaction",
        title: "Add transaction",
        description: "Create a new transaction",
        icon: <Plus className="w-4 h-4" />,
        category: "Actions",
        action: () => router.push("/transactions?action=add"),
        keywords: ["create", "new", "expense", "income"],
      },
      {
        id: "toggle-privacy",
        title: privacyMode ? "Show amounts" : "Hide amounts",
        description: "Mask every balance and figure on screen",
        icon: privacyMode ? <Eye className="w-4 h-4" /> : <EyeOff className="w-4 h-4" />,
        category: "Preferences",
        action: togglePrivacyMode,
        keywords: ["privacy", "hide", "mask", "screenshot"],
      },
      {
        id: "toggle-theme",
        title: isDark ? "Switch to light mode" : "Switch to dark mode",
        description: "Toggle between light and dark theme",
        icon: isDark ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />,
        category: "Preferences",
        action: toggleTheme,
        keywords: ["theme", "dark", "light", "mode"],
      },
    ];
  }, [router, isDark, toggleTheme, privacyMode, togglePrivacyMode]);

  const filteredCommands = useMemo(() => {
    if (!query) return commands;

    const lowerQuery = query.toLowerCase();
    return commands.filter((cmd) => {
      const titleMatch = cmd.title.toLowerCase().includes(lowerQuery);
      const descMatch = cmd.description?.toLowerCase().includes(lowerQuery);
      const keywordMatch = cmd.keywords?.some((k) =>
        k.toLowerCase().includes(lowerQuery)
      );
      return titleMatch || descMatch || keywordMatch;
    });
  }, [commands, query]);

  const groupedCommands = useMemo(() => {
    const groups: Record<string, CommandItem[]> = {};
    filteredCommands.forEach((cmd) => {
      if (!groups[cmd.category]) {
        groups[cmd.category] = [];
      }
      groups[cmd.category].push(cmd);
    });
    return groups;
  }, [filteredCommands]);

  useEffect(() => {
    if (isOpen) {
      setQuery("");
      setSelectedIndex(0);
      setTimeout(() => inputRef.current?.focus(), 0);
    }
  }, [isOpen]);

  useEffect(() => {
    setSelectedIndex(0);
  }, [query]);

  const handleKeyDown = useCallback(
    (e: KeyboardEvent) => {
      if (!isOpen) return;

      switch (e.key) {
        case "ArrowDown":
          e.preventDefault();
          setSelectedIndex((prev) =>
            prev < filteredCommands.length - 1 ? prev + 1 : 0
          );
          break;
        case "ArrowUp":
          e.preventDefault();
          setSelectedIndex((prev) =>
            prev > 0 ? prev - 1 : filteredCommands.length - 1
          );
          break;
        case "Enter":
          e.preventDefault();
          if (filteredCommands[selectedIndex]) {
            filteredCommands[selectedIndex].action();
            onClose();
          }
          break;
        case "Escape":
          e.preventDefault();
          onClose();
          break;
      }
    },
    [isOpen, filteredCommands, selectedIndex, onClose]
  );

  useEffect(() => {
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [handleKeyDown]);

  useEffect(() => {
    if (listRef.current) {
      const selectedElement = listRef.current.querySelector(
        `[data-index="${selectedIndex}"]`
      );
      selectedElement?.scrollIntoView({ block: "nearest" });
    }
  }, [selectedIndex]);

  if (!isOpen) return null;

  const content = (
    <AnimatePresence>
      {isOpen && (
        <>
          {/* Backdrop */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.15 }}
            className="fixed inset-0 z-50 bg-ink/30 backdrop-blur-[2px]"
            onClick={onClose}
          />

          {/* Palette */}
          <motion.div
            initial={{ opacity: 0, scale: 0.95, y: -20 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.95, y: -20 }}
            transition={{ duration: 0.15 }}
            className="fixed inset-x-4 top-[20%] z-50 mx-auto max-w-xl"
          >
            <div className="overflow-hidden rounded-xl border border-line bg-surface shadow-xl">
              {/* Search Input */}
              <div className="flex items-center gap-3 border-b border-line px-4">
                <Search className="w-5 h-5 text-ink-subtle" />
                <input
                  ref={inputRef}
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search pages and commands..."
                  aria-label="Search pages and commands"
                  className="h-14 flex-1 bg-transparent text-ink placeholder:text-ink-subtle focus:outline-none"
                />
                <kbd className="hidden items-center gap-1 rounded border border-line bg-muted px-2 py-1 text-xs text-ink-subtle sm:flex">
                  ESC
                </kbd>
              </div>

              {/* Results */}
              <div ref={listRef} className="max-h-80 overflow-y-auto p-2">
                {filteredCommands.length === 0 ? (
                  <div className="px-4 py-8 text-center text-ink-muted">
                    No results found for &quot;{query}&quot;
                  </div>
                ) : (
                  Object.entries(groupedCommands).map(([category, items]) => (
                    <div key={category} className="mb-2 last:mb-0">
                      <div className="px-3 py-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-subtle">
                        {category}
                      </div>
                      {items.map((item, index) => {
                        const globalIndex = filteredCommands.indexOf(item);
                        const isSelected = globalIndex === selectedIndex;

                        return (
                          <button
                            type="button"
                            key={item.id}
                            data-index={globalIndex}
                            onClick={() => {
                              item.action();
                              onClose();
                            }}
                            onMouseEnter={() => setSelectedIndex(globalIndex)}
                            className={cn(
                              "w-full flex items-center gap-3 px-3 py-2 rounded-lg text-left transition-colors",
                              isSelected
                                ? "bg-brand-soft text-brand-strong"
                                : "text-ink-muted hover:bg-muted"
                            )}
                          >
                            <div
                              className={cn(
                                "p-1.5 rounded-md",
                                isSelected
                                  ? "bg-surface text-brand"
                                  : "bg-muted text-ink-subtle"
                              )}
                            >
                              {item.icon}
                            </div>
                            <div className="flex-1 min-w-0">
                              <div className="font-medium truncate">
                                {item.title}
                              </div>
                              {item.description && (
                                <div className="truncate text-xs text-ink-subtle">
                                  {item.description}
                                </div>
                              )}
                            </div>
                            {isSelected && (
                              <ArrowRight className="w-4 h-4 text-brand" />
                            )}
                          </button>
                        );
                      })}
                    </div>
                  ))
                )}
              </div>

              {/* Footer */}
              <div className="flex items-center justify-between border-t border-line bg-muted/50 px-4 py-2 text-xs text-ink-subtle">
                <div className="flex items-center gap-4">
                  <span className="flex items-center gap-1">
                    <kbd className="rounded border border-line bg-surface px-1.5 py-0.5">
                      ↑↓
                    </kbd>
                    Navigate
                  </span>
                  <span className="flex items-center gap-1">
                    <kbd className="rounded border border-line bg-surface px-1.5 py-0.5">
                      ↵
                    </kbd>
                    Select
                  </span>
                </div>
                <span className="text-ink-subtle">
                  {filteredCommands.length} commands
                </span>
              </div>
            </div>
          </motion.div>
        </>
      )}
    </AnimatePresence>
  );

  if (!mounted) return null;

  return createPortal(content, document.body);
}
