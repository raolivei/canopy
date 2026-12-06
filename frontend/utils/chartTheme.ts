/**
 * Chart styling from the design tokens in styles/globals.css.
 *
 * Every colour is a CSS variable reference (`rgb(var(--chart-1))`). Tooltip
 * styles are HTML and SVG presentation attributes accept `var()`, so charts
 * follow the light/dark theme the moment `.dark` toggles, with no re-render.
 * The `isDarkMode` parameters are kept for existing call sites and ignored.
 */

const token = (name: string, alpha?: number) =>
  alpha === undefined ? `rgb(var(--${name}))` : `rgb(var(--${name}) / ${alpha})`;

export const CHART_COLORS = {
  primary: token("chart-1"),
  primaryDark: token("brand-strong"),
  accent: token("chart-2"),
  success: token("positive"),
  successDark: token("positive"),
  warning: token("chart-3"),
  danger: token("negative"),
  purple: token("chart-7"),
  pink: token("chart-5"),
  cyan: token("chart-4"),
  blue: token("chart-4"),
  orange: token("chart-3"),
  muted: token("chart-8"),
} as const;

/** Series colours in order of use. */
export const CHART_PALETTE = [
  token("chart-1"),
  token("chart-2"),
  token("chart-3"),
  token("chart-4"),
  token("chart-5"),
  token("chart-6"),
  token("chart-7"),
  token("chart-8"),
] as const;

/** Allocation donuts use the same ordered palette. */
export const ALLOCATION_PALETTE = CHART_PALETTE;

export function getGradientDef(id: string, color: string, opacity = 0.3) {
  return {
    id,
    color,
    topOpacity: opacity,
    bottomOpacity: 0,
  };
}

const tooltip = {
  backgroundColor: token("surface"),
  border: `1px solid ${token("line")}`,
  borderRadius: "10px",
  boxShadow: "0 8px 24px -6px rgb(0 0 0 / 0.18)",
  padding: "10px 12px",
  fontSize: "13px",
  color: token("ink"),
} as const;

export const tooltipStyle = { light: tooltip, dark: tooltip } as const;

export function getTooltipStyle(_isDarkMode?: boolean) {
  return tooltip;
}

export const gridStyle = {
  strokeDasharray: "3 3",
  light: { stroke: token("line") },
  dark: { stroke: token("line") },
} as const;

export function getGridProps(_isDarkMode?: boolean) {
  return {
    strokeDasharray: gridStyle.strokeDasharray,
    stroke: token("line"),
    vertical: false,
  };
}

const axisTick = { fill: token("ink-subtle"), fontSize: 12 } as const;

export const axisStyle = { light: axisTick, dark: axisTick } as const;

export function getAxisProps(_isDarkMode?: boolean) {
  return {
    tick: axisTick,
    tickLine: false,
    axisLine: false,
  };
}

export const chartMargin = {
  compact: { top: 5, right: 5, left: 0, bottom: 0 },
  default: { top: 10, right: 10, left: 0, bottom: 0 },
  spacious: { top: 20, right: 20, left: 10, bottom: 10 },
} as const;

export const chartHeight = {
  sm: 200,
  md: 256,
  lg: 320,
  xl: 400,
} as const;

export function formatCompactValue(value: number, prefix = "$"): string {
  if (Math.abs(value) >= 1_000_000) {
    return `${prefix}${(value / 1_000_000).toFixed(1)}M`;
  }
  if (Math.abs(value) >= 1_000) {
    return `${prefix}${(value / 1_000).toFixed(0)}K`;
  }
  return `${prefix}${value.toFixed(0)}`;
}

export function isDarkMode(): boolean {
  if (typeof window === "undefined") return false;
  return document.documentElement.classList.contains("dark");
}
