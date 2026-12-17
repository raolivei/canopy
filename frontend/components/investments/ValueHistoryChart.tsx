import React from "react";
import { format, parseISO } from "date-fns";
import { Area, AreaChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { useMoney } from "@/hooks/useMoney";
import type { TimelinePoint } from "@/utils/investments";
import { CHART_COLORS, getAxisProps, getGridProps, getTooltipStyle } from "@/utils/chartTheme";

const SERIES = [
  { key: "investments", label: "All investments", color: CHART_COLORS.primary },
  { key: "holdings", label: "Ledger holdings", color: CHART_COLORS.accent },
] as const;

/**
 * Investments at each month end from the net-worth timeline: ledger holdings
 * at that day's close and rate, and with account balances the ledger doesn't
 * value. Incomplete points are marked in the tooltip.
 */
export function ValueHistoryChart({ points }: { points: TimelinePoint[] }) {
  const { fmt, fmtCompact } = useMoney();
  const data = points.map((p) => ({
    date: p.date,
    investments: p.investments,
    holdings: p.holdings,
    complete: p.complete,
  }));

  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <defs>
          {SERIES.map((s) => (
            <linearGradient key={s.key} id={`investments-${s.key}-fill`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={s.color} stopOpacity={0.22} />
              <stop offset="100%" stopColor={s.color} stopOpacity={0} />
            </linearGradient>
          ))}
        </defs>
        <CartesianGrid {...getGridProps()} />
        <XAxis
          dataKey="date"
          tickFormatter={(d: string) => format(parseISO(d), "MMM yy")}
          minTickGap={28}
          {...getAxisProps()}
        />
        <YAxis tickFormatter={(v: number) => fmtCompact(v, "CAD")} width={72} {...getAxisProps()} />
        <Tooltip
          contentStyle={getTooltipStyle()}
          labelFormatter={(d, payload) => {
            const label = format(parseISO(String(d)), "MMM d, yyyy");
            const complete = payload?.[0]?.payload?.complete;
            return complete === false ? `${label} · incomplete` : label;
          }}
          formatter={(v, name) => [fmt(Number(v), "CAD"), SERIES.find((s) => s.key === name)?.label ?? String(name)]}
        />
        <Legend formatter={(name) => SERIES.find((s) => s.key === name)?.label ?? name} />
        {SERIES.map((s) => (
          <Area
            key={s.key}
            type="monotone"
            dataKey={s.key}
            stroke={s.color}
            strokeWidth={2}
            fill={`url(#investments-${s.key}-fill)`}
            isAnimationActive={false}
          />
        ))}
      </AreaChart>
    </ResponsiveContainer>
  );
}
