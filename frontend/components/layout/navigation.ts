/**
 * The single source of navigation for the sidebar, the mobile bar and its
 * "More" sheet, and the command palette. Adding a page means adding it here
 * once; `__tests__/components/layout/navigation.test.ts` checks that every
 * page stays reachable on desktop, on mobile and from the palette.
 */

import {
  Activity,
  ArrowLeftRight,
  BarChart2,
  FileText,
  Landmark,
  LayoutDashboard,
  PiggyBank,
  Plug,
  Receipt,
  Settings,
  Target,
  TrendingUp,
  UploadCloud,
  type LucideIcon,
} from "lucide-react";

import type { Workspace } from "@/hooks/useWorkspace";

export interface NavItem {
  name: string;
  href: string;
  icon: LucideIcon;
  /** Label for the mobile bottom bar when `name` is too long. */
  shortName?: string;
  /** Extra search terms for the command palette. */
  keywords?: string[];
}

export interface NavSection {
  /** Omitted for the leading, unlabelled group. */
  title?: string;
  items: NavItem[];
}

export const walletSections: NavSection[] = [
  {
    items: [
      { name: "Overview", href: "/", icon: LayoutDashboard, keywords: ["home", "dashboard", "net worth"] },
      {
        name: "Accounts",
        href: "/accounts",
        icon: Landmark,
        keywords: ["bank", "chequing", "savings", "credit card", "loan", "balance"],
      },
      {
        name: "Investments",
        href: "/portfolio",
        icon: TrendingUp,
        keywords: ["holdings", "portfolio", "stocks", "etf", "crypto", "average cost"],
      },
    ],
  },
  {
    title: "Cash",
    items: [
      { name: "Transactions", href: "/transactions", icon: Receipt, keywords: ["spending", "purchases"] },
      { name: "Cash Flow", href: "/cashflow", icon: Activity, keywords: ["income", "expenses", "savings rate"] },
      { name: "Budgets", href: "/budgets", icon: PiggyBank, keywords: ["limits", "categories"] },
      { name: "Exchange", href: "/exchange", icon: ArrowLeftRight, keywords: ["currency", "fx", "wise", "brl", "usd"] },
    ],
  },
  {
    title: "Analysis",
    items: [
      { name: "Insights", href: "/insights", icon: Target, keywords: ["fire", "retirement", "projections"] },
      { name: "Annual Report", href: "/report", icon: BarChart2, keywords: ["year", "summary"] },
    ],
  },
  {
    title: "Data",
    items: [
      { name: "Import", href: "/import", icon: UploadCloud, keywords: ["csv", "upload", "statement"] },
      { name: "Integrations", href: "/settings/integrations", icon: Plug, keywords: ["wise", "questrade", "api"] },
      { name: "Settings", href: "/settings", icon: Settings, keywords: ["preferences", "theme", "privacy"] },
    ],
  },
];

export const taxSections: NavSection[] = [
  { items: [{ name: "Tax overview", shortName: "Tax", href: "/tax", icon: FileText, keywords: ["cra", "tax year"] }] },
  { title: "Data", items: [{ name: "Settings", href: "/settings", icon: Settings }] },
];

/** Bottom-bar shortcuts; everything else lives in the "More" sheet. */
export const mobileWalletPrimary: NavItem[] = [
  walletSections[0].items[0],
  walletSections[0].items[1],
  walletSections[0].items[2],
  walletSections[1].items[0],
];

export const mobileTaxPrimary: NavItem[] = [taxSections[0].items[0]];

export function sectionsFor(workspace: Workspace): NavSection[] {
  return workspace === "tax" ? taxSections : walletSections;
}

/** Every navigable page in a workspace, in display order. */
export function navigationFor(workspace: Workspace): NavItem[] {
  return sectionsFor(workspace).flatMap((section) => section.items);
}

export function mobilePrimaryFor(workspace: Workspace): NavItem[] {
  return workspace === "tax" ? mobileTaxPrimary : mobileWalletPrimary;
}

/** Sections for the mobile "More" sheet: every page not on the bottom bar. */
export function mobileMoreSectionsFor(workspace: Workspace): NavSection[] {
  const primary = new Set(mobilePrimaryFor(workspace).map((item) => item.href));
  return sectionsFor(workspace)
    .map((section) => ({ ...section, items: section.items.filter((item) => !primary.has(item.href)) }))
    .filter((section) => section.items.length > 0);
}

const IMPORT_PATHS = ["/import", "/portfolio/wealthsimple-import", "/portfolio/monarch-import", "/portfolio/import"];

/** Active-state rule: exact match, or a child route of a non-root item. */
export function navItemIsActive(pathname: string, href: string): boolean {
  if (href === "/import") {
    return IMPORT_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`));
  }
  if (pathname === href) return true;
  if (href === "/") return false;
  if (href === "/settings") return pathname === "/settings";
  if (href === "/portfolio" && IMPORT_PATHS.includes(pathname)) return false;
  const prefix = href.endsWith("/") ? href : `${href}/`;
  return pathname.startsWith(prefix);
}
