import React, { useMemo } from "react";
import Link from "next/link";
import { useRouter } from "next/router";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";

import PageLayout, { PageHeader } from "@/components/layout/PageLayout";
import { EventsTable } from "@/components/investments/EventsTable";
import { FractionPct, HoldingsTable } from "@/components/investments/HoldingsTable";
import { NeedsAttention } from "@/components/investments/NeedsAttention";
import { Quantity } from "@/components/investments/Quantity";
import { MetricCard } from "@/components/ui/MetricCard";
import { Money } from "@/components/ui/Money";
import { SkeletonMetricCard, SkeletonTable } from "@/components/ui/Skeleton";
import { api, describeApiError } from "@/lib/api";
import { costSource, type PositionsResponse, type TradeEvent } from "@/utils/investments";

function sum(values: (number | null)[]): number | null {
  return values.some((v) => v == null) ? null : values.reduce<number>((a, v) => a + (v as number), 0);
}

/** One security: each account's position, the tax ACB pool, flags and every ledger event. */
export default function HoldingPage() {
  const router = useRouter();
  const ticker = typeof router.query.ticker === "string" ? router.query.ticker : "";

  const positions = useQuery({
    queryKey: ["investments", "positions", "account"],
    queryFn: () => api.get<PositionsResponse>("/v1/portfolio/positions", { query: { view: "account" } }),
    enabled: Boolean(ticker),
  });
  const tax = useQuery({
    queryKey: ["investments", "positions", "tax"],
    queryFn: () => api.get<PositionsResponse>("/v1/portfolio/positions", { query: { view: "tax" } }),
    enabled: Boolean(ticker),
  });
  const events = useQuery({
    queryKey: ["investments", "events", ticker],
    queryFn: () => api.get<TradeEvent[]>("/v1/ledger/events", { query: { ticker, limit: 5000 } }),
    enabled: Boolean(ticker),
  });

  const rows = useMemo(() => positions.data?.positions.filter((p) => p.ticker === ticker) ?? [], [positions.data, ticker]);
  const pool = tax.data?.positions.find((p) => p.ticker === ticker);
  const flags = useMemo(() => positions.data?.flags.filter((f) => f.ticker === ticker) ?? [], [positions.data, ticker]);
  const first = rows[0];
  const source = first ? costSource(first) : null;
  const units = sum(rows.map((r) => r.quantity));
  const value = sum(rows.map((r) => r.market_value_cad));
  const cost = sum(rows.map((r) => r.cost_cad));
  const gain = value != null && cost != null ? value - cost : null;

  return (
    <PageLayout title={ticker || "Holding"} description="One security across accounts.">
      <Link
        href="/investments"
        className="mb-3 inline-flex items-center gap-1 text-sm text-ink-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />
        Investments
      </Link>
      <PageHeader
        title={ticker}
        description={
          first
            ? [first.name, first.currency, first.price_as_of && `price as of ${first.price_as_of}`, source]
                .filter(Boolean)
                .join(" · ")
            : undefined
        }
      />

      {positions.isLoading && (
        <div className="mb-6 grid grid-cols-1 gap-3 min-[380px]:grid-cols-2 lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <SkeletonMetricCard key={i} />
          ))}
        </div>
      )}
      {positions.error && (
        <div role="alert" className="mb-6 rounded-lg border border-line bg-surface p-4 text-sm text-negative">
          {describeApiError(positions.error)}
        </div>
      )}

      {positions.data && rows.length === 0 && (
        <p className="mb-6 rounded-lg border border-line bg-surface p-4 text-sm text-ink-muted">
          No open position in {ticker}. Its events, if any, are below.
        </p>
      )}

      {rows.length > 0 && (
        <>
          <div className="mb-6 grid grid-cols-1 gap-3 min-[380px]:grid-cols-2 lg:grid-cols-4">
            <MetricCard label="Units" value={<Quantity value={units} />} hint={`${rows.length} account${rows.length === 1 ? "" : "s"}`} />
            <MetricCard
              label="Price"
              value={<Money value={first.price} currency={first.currency} />}
              hint={first.price_as_of ? `As of ${first.price_as_of}` : "No price stored"}
            />
            <MetricCard label="Market value" value={<Money value={value} />} hint={<>Cost <Money value={cost} /></>} />
            <MetricCard
              label="Unrealized (CAD)"
              value={<Money value={gain} signed tone="auto" />}
              hint={gain != null && cost ? <FractionPct value={gain / cost} /> : "Unknown while a cost or price is"}
            />
          </div>

          <section aria-labelledby="holding-accounts" className="mb-6">
            <h2 id="holding-accounts" className="mb-2 text-base font-semibold text-ink">
              By account
            </h2>
            <div className="overflow-hidden rounded-lg border border-line bg-surface">
              <HoldingsTable positions={rows} view="account" />
            </div>
          </section>
        </>
      )}

      {pool && (
        <section aria-labelledby="holding-acb" className="mb-6 rounded-lg border border-line bg-surface p-4">
          <h2 id="holding-acb" className="text-base font-semibold text-ink">
            Tax view (ACB)
          </h2>
          <p className="mt-1 text-sm text-ink-muted">
            <Quantity value={pool.quantity} /> units across non-registered accounts at{" "}
            <Money value={pool.average_cost_cad} /> per unit: ACB <Money value={pool.cost_cad} className="font-medium text-ink" />
            , unrealized <Money value={pool.unrealized_gain_cad} signed tone="auto" />.
          </p>
        </section>
      )}

      {flags.length > 0 && (
        <div className="mb-6">
          <NeedsAttention flags={flags} />
        </div>
      )}

      <section aria-labelledby="holding-events">
        <h2 id="holding-events" className="mb-2 text-base font-semibold text-ink">
          Ledger events
        </h2>
        {events.isLoading && <SkeletonTable rows={6} columns={7} />}
        {events.error && (
          <p role="alert" className="text-sm text-negative">
            {describeApiError(events.error)}
          </p>
        )}
        {events.data && (
          <div className="overflow-hidden rounded-lg border border-line bg-surface">
            <EventsTable events={events.data} showTicker={false} />
          </div>
        )}
      </section>
    </PageLayout>
  );
}
