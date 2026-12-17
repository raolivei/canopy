import React from "react";
import { differenceInCalendarDays, format, parseISO } from "date-fns";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { useMoney } from "@/hooks/useMoney";
import type { BalancePoint } from "@/utils/accounts";
import { CHART_COLORS, getAxisProps, getGridProps, getTooltipStyle } from "@/utils/chartTheme";

interface BalanceHistoryChartProps {
  points: BalancePoint[];
  currency: string;
  /** Series name in the tooltip, e.g. "Balance" or "Owed". */
  seriesLabel: string;
}

/** Dated balances as an area chart; axis and tooltip amounts follow privacy mode. */
export function BalanceHistoryChart({ points, currency, seriesLabel }: BalanceHistoryChartProps) {
  const { fmt, fmtCompact } = useMoney();
  const data = points.map((p) => ({ date: p.as_of, balance: p.balance }));
  // Two snapshots can fall in one month, so month labels would repeat; days stay unique.
  const spanDays =
    points.length > 1 ? differenceInCalendarDays(parseISO(points[points.length - 1].as_of), parseISO(points[0].as_of)) : 0;
  const tickFormat = spanDays > 400 ? "MMM yy" : "MMM d";

  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id="account-balance-fill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={CHART_COLORS.primary} stopOpacity={0.25} />
            <stop offset="100%" stopColor={CHART_COLORS.primary} stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid {...getGridProps()} />
        <XAxis
          dataKey="date"
          tickFormatter={(d: string) => format(parseISO(d), tickFormat)}
          minTickGap={28}
          {...getAxisProps()}
        />
        <YAxis tickFormatter={(v: number) => fmtCompact(v, currency)} width={72} {...getAxisProps()} />
        <Tooltip
          contentStyle={getTooltipStyle()}
          labelFormatter={(d) => format(parseISO(String(d)), "MMM d, yyyy")}
          formatter={(v) => [fmt(Number(v), currency), seriesLabel]}
        />
        <Area
          type="monotone"
          dataKey="balance"
          stroke={CHART_COLORS.primary}
          strokeWidth={2}
          fill="url(#account-balance-fill)"
          isAnimationActive={false}
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}
