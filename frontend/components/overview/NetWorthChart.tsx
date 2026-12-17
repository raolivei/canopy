import React from "react";
import { format, parseISO } from "date-fns";
import { Area, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { useMoney } from "@/hooks/useMoney";
import type { TimelinePoint } from "@/utils/investments";
import { CHART_COLORS, getAxisProps, getGridProps, getTooltipStyle } from "@/utils/chartTheme";

const LABELS: Record<string, string> = {
  investments: "Investments",
  cash: "Cash",
  debt: "Owed",
  net_worth: "Net worth",
};

/** Assets stacked (investments, cash), what's owed as a line, and net worth on top. CAD. */
export function NetWorthChart({ points }: { points: TimelinePoint[] }) {
  const { fmt, fmtCompact } = useMoney();
  const data = points.map((p) => ({
    date: p.date,
    investments: p.investments,
    cash: p.cash,
    debt: p.debt,
    net_worth: p.net_worth,
    complete: p.complete,
  }));

  return (
    <ResponsiveContainer width="100%" height="100%">
      <ComposedChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <CartesianGrid {...getGridProps()} />
        <XAxis dataKey="date" tickFormatter={(d: string) => format(parseISO(d), "MMM yy")} minTickGap={28} {...getAxisProps()} />
        <YAxis tickFormatter={(v: number) => fmtCompact(v, "CAD")} width={72} {...getAxisProps()} />
        <Tooltip
          contentStyle={getTooltipStyle()}
          labelFormatter={(d, payload) => {
            const label = format(parseISO(String(d)), "MMM d, yyyy");
            return payload?.[0]?.payload?.complete === false ? `${label} · incomplete` : label;
          }}
          formatter={(v, name) => [fmt(Number(v), "CAD"), LABELS[String(name)] ?? String(name)]}
        />
        <Legend formatter={(name) => LABELS[name] ?? name} />
        <Area
          type="monotone"
          dataKey="investments"
          stackId="assets"
          stroke={CHART_COLORS.primary}
          fill={CHART_COLORS.primary}
          fillOpacity={0.18}
          isAnimationActive={false}
        />
        <Area
          type="monotone"
          dataKey="cash"
          stackId="assets"
          stroke={CHART_COLORS.accent}
          fill={CHART_COLORS.accent}
          fillOpacity={0.18}
          isAnimationActive={false}
        />
        <Line type="monotone" dataKey="debt" stroke={CHART_COLORS.danger} strokeWidth={1.5} strokeDasharray="4 3" dot={false} isAnimationActive={false} />
        <Line type="monotone" dataKey="net_worth" stroke={CHART_COLORS.primaryDark} strokeWidth={2.5} dot={false} isAnimationActive={false} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}
