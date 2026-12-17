import React, { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/router";
import { useQuery } from "@tanstack/react-query";
import { format } from "date-fns";
import { ArrowRight, CreditCard, Gauge, TrendingUp, UploadCloud, Wallet } from "lucide-react";

import PageLayout, { PageHeader } from "@/components/layout/PageLayout";
import { UtilizationMeter } from "@/components/accounts/UtilizationMeter";
import { NetWorthChart } from "@/components/overview/NetWorthChart";
import { Button } from "@/components/ui/Button";
import { MetricCard } from "@/components/ui/MetricCard";
import { Delta, Money } from "@/components/ui/Money";
import { PageHero } from "@/components/ui/PageHero";
import { PeriodSelector } from "@/components/ui/PeriodSelector";
import { SkeletonChart, SkeletonMetricCard } from "@/components/ui/Skeleton";
import { useMoney } from "@/hooks/useMoney";
import { api, describeApiError } from "@/lib/api";
import { accountHref, cardUtilization, formatAccountDate, type Account, type AccountsResponse } from "@/utils/accounts";
import { filterByPeriod, type TimePeriod } from "@/utils/dateFiltering";
import type { PositionsResponse, TimelineResponse } from "@/utils/investments";
import { changeSince, freshness, incompleteReasons, topHoldings, upcomingPayments } from "@/utils/overview";
import { cn } from "@/utils/cn";

interface RecentTransaction {
  id: number;
  description: string;
  merchant?: string | null;
  amount: number;
  currency: string;
  date: string;
  category?: string | null;
  account?: string | null;
}

function Panel({
  title,
  href,
  linkLabel,
  children,
}: {
  title: string;
  href: string;
  linkLabel: string;
  children: React.ReactNode;
}) {
  const id = `overview-${title.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  return (
    <section aria-labelledby={id} className="rounded-lg border border-line bg-surface">
      <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
        <h2 id={id} className="text-base font-semibold text-ink">
          {title}
        </h2>
        <Link
          href={href}
          className="inline-flex items-center gap-1 text-sm text-ink-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
        >
          {linkLabel}
          <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
        </Link>
      </div>
      <div className="p-4">{children}</div>
    </section>
  );
}

function PaymentRow({ account }: { account: Account }) {
  const { pct } = useMoney();
  const currency = account.currency || "CAD";
  return (
    <li>
      <Link
        href={accountHref(account)}
        className="block rounded-md px-2 py-2 hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
      >
        <div className="flex items-baseline justify-between gap-3">
          <span className="min-w-0 truncate text-sm font-medium text-ink">{account.name}</span>
          <Money value={account.balance} currency={currency} className="shrink-0 text-sm font-medium text-ink" />
        </div>
        <div className="mt-0.5 flex flex-wrap justify-between gap-x-3 text-xs text-ink-muted">
          <span>
            {account.next_payment_due ? `Due ${formatAccountDate(account.next_payment_due)}` : "No due date recorded"}
            {account.minimum_payment != null && (
              <>
                {" · min "}
                <Money value={account.minimum_payment} currency={currency} />
              </>
            )}
          </span>
          {account.utilization != null && <span>{pct(account.utilization * 100, 0)} used</span>}
        </div>
        {account.utilization != null && (
          <UtilizationMeter ratio={account.utilization} label={`${account.name} credit used`} className="mt-1.5" />
        )}
      </Link>
    </li>
  );
}

export default function Overview() {
  const router = useRouter();
  const { pct } = useMoney();
  const [period, setPeriod] = useState<TimePeriod>("1y");
  const today = format(new Date(), "yyyy-MM-dd");

  const timeline = useQuery({
    queryKey: ["investments", "timeline"],
    queryFn: () => api.get<TimelineResponse>("/v1/networth/timeline"),
  });
  const accounts = useQuery({
    queryKey: ["accounts"],
    queryFn: () => api.get<AccountsResponse>("/v1/accounts/"),
  });
  const positions = useQuery({
    queryKey: ["investments", "positions", "account"],
    queryFn: () => api.get<PositionsResponse>("/v1/portfolio/positions", { query: { view: "account" } }),
  });
  const transactions = useQuery({
    queryKey: ["overview", "transactions"],
    queryFn: () => api.get<RecentTransaction[]>("/v1/transactions/", { query: { limit: 8 } }),
  });

  const points = useMemo(() => timeline.data?.points ?? [], [timeline.data]);
  const latest = points[points.length - 1];
  const shown = useMemo(() => filterByPeriod(points, (p) => p.date, period), [points, period]);
  const lastMonth = changeSince(points, 1);
  const lastYear = changeSince(points, 12);
  const reasons = incompleteReasons(latest, timeline.data?.stale_after_days ?? 45);
  const accountList = accounts.data?.accounts ?? [];
  const usdRate = accounts.data?.fx.source === "display_fallback_usdcad" ? null : accounts.data?.fx.usd_cad_rate ?? null;
  const missingCardRate = accountList.some(
    (a) => (a.kind === "credit" || a.kind === "line_of_credit") && a.credit_limit && a.currency !== "CAD" &&
      (a.currency !== "USD" || !usdRate || usdRate <= 0),
  );
  const utilization = missingCardRate ? null : cardUtilization(accountList, "COMBINED_CAD", usdRate);
  const payments = upcomingPayments(accountList, today);
  const holdings = topHoldings(positions.data?.positions ?? []);
  const fresh = freshness(accountList, positions.data?.positions ?? []);
  const goToImport = () => router.push("/import");

  return (
    <PageLayout title="Overview" description="Net worth, accounts, cards and investments at a glance.">
      <PageHeader
        title="Overview"
        description="Everything you own and owe, in CAD."
        actions={
          <Button variant="primary" leftIcon={<UploadCloud className="h-4 w-4" />} onClick={goToImport}>
            Import statements
          </Button>
        }
      />

      {timeline.isLoading && (
        <div className="mb-6 space-y-4">
          <SkeletonChart />
          <div className="grid grid-cols-1 gap-3 min-[380px]:grid-cols-2 lg:grid-cols-4">
            {[0, 1, 2, 3].map((i) => (
              <SkeletonMetricCard key={i} />
            ))}
          </div>
        </div>
      )}
      {timeline.error && (
        <div role="alert" className="mb-6 rounded-lg border border-line bg-surface p-4 text-sm text-negative">
          {describeApiError(timeline.error)}
        </div>
      )}

      {timeline.data && !latest && (
        <div className="rounded-lg border border-line bg-surface p-10 text-center">
          <span className="mb-4 inline-flex rounded-xl bg-muted p-3">
            <Wallet className="h-8 w-8 text-ink-subtle" aria-hidden="true" />
          </span>
          <h2 className="mb-2 text-lg font-semibold text-ink">Nothing to add up yet</h2>
          <p className="mx-auto mb-6 max-w-md text-ink-muted">
            Import bank, card and broker statements, and Canopy builds your net worth month by month.
          </p>
          <Button variant="primary" leftIcon={<UploadCloud className="h-4 w-4" />} onClick={goToImport}>
            Import statements
          </Button>
        </div>
      )}

      {latest && (
        <>
          <PageHero
            label="Net worth"
            value={<Money value={latest.net_worth} />}
            delta={
              <>
                {lastMonth && (
                  <span className="inline-flex flex-wrap items-center gap-1">
                    <Delta amount={lastMonth.amount} percent={lastMonth.pct} /> since {formatAccountDate(lastMonth.from)}
                  </span>
                )}
                {lastYear && (
                  <span className="inline-flex flex-wrap items-center gap-1">
                    <Delta amount={lastYear.amount} percent={lastYear.pct} /> since {formatAccountDate(lastYear.from)}
                  </span>
                )}
              </>
            }
            hint={reasons.length ? `${latest.complete ? "Includes " : "Incomplete: "}${reasons.join("; ")}` : `As of ${formatAccountDate(latest.date)}`}
            actions={<PeriodSelector selectedPeriod={period} onPeriodChange={setPeriod} />}
            className="mb-6"
          >
            {shown.length > 1 ? (
              <figure className="h-72">
                <figcaption className="sr-only">Net worth, investments, cash and debt at each month end, in CAD</figcaption>
                <NetWorthChart points={shown} />
              </figure>
            ) : (
              <p className="text-sm text-ink-muted">The chart fills in as month ends pass.</p>
            )}
          </PageHero>

          <div className="mb-6 grid grid-cols-1 gap-3 min-[380px]:grid-cols-2 lg:grid-cols-4">
            <MetricCard
              label="Investments"
              value={<Money value={latest.investments} />}
              hint={latest.unpriced.length ? `${latest.unpriced.length} not priced` : "Holdings and account balances"}
              icon={TrendingUp}
              href="/investments"
            />
            <MetricCard label="Cash" value={<Money value={latest.cash} />} hint="Bank balances" icon={Wallet} href="/accounts" />
            <MetricCard
              label="Owed"
              value={<Money value={latest.debt} />}
              hint="Cards, lines of credit and loans"
              icon={CreditCard}
              href="/accounts"
            />
            <MetricCard
              label="Card utilization"
              value={utilization ? pct(utilization.ratio * 100, 0) : "—"}
              hint={
                utilization ? (
                  <>
                    <Money value={utilization.owed} /> of <Money value={utilization.limit} />
                  </>
                ) : (
                  missingCardRate ? "Exchange rate unavailable" : "No card limits recorded"
                )
              }
              icon={Gauge}
              href="/accounts"
            />
          </div>
        </>
      )}

      <div className="mb-6 grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Panel title="Upcoming payments" href="/accounts" linkLabel="All accounts">
          {accounts.isLoading && <p className="text-sm text-ink-muted">Loading…</p>}
          {accounts.error && <p className="text-sm text-negative">{describeApiError(accounts.error)}</p>}
          {accounts.data && payments.length === 0 && <p className="text-sm text-ink-muted">No card balances or due dates recorded.</p>}
          {payments.length > 0 && (
            <ul className="-mx-2 space-y-1">
              {payments.map((account) => (
                <PaymentRow key={account.id} account={account} />
              ))}
            </ul>
          )}
        </Panel>

        <Panel title="Investments" href="/investments" linkLabel="All holdings">
          {positions.isLoading && <p className="text-sm text-ink-muted">Loading…</p>}
          {positions.error && <p className="text-sm text-negative">{describeApiError(positions.error)}</p>}
          {positions.data && positions.data.positions.length === 0 && (
            <p className="text-sm text-ink-muted">No holdings in the trade ledger yet.</p>
          )}
          {positions.data && positions.data.positions.length > 0 && (
            <>
              <div className="mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1 [&>*]:flex-wrap">
                <Money value={holdings.length ? positions.data.totals.market_value_cad : null} className="text-2xl font-semibold text-ink" />
                {positions.data.totals.unrealized_gain_cad != null ? (
                  <>
                    <Delta
                      amount={positions.data.totals.unrealized_gain_cad}
                      percent={positions.data.totals.unrealized_pct != null ? positions.data.totals.unrealized_pct * 100 : null}
                    />
                    <span className="text-xs text-ink-subtle">unrealized</span>
                  </>
                ) : (
                  <span className="text-xs text-ink-subtle">Unrealized gain unavailable</span>
                )}
              </div>
              <ul aria-label="Largest holdings" className="divide-y divide-line">
                {holdings.map((h) => (
                  <li key={h.ticker} className="flex items-center justify-between gap-3 py-2">
                    <Link
                      href={`/investments/${encodeURIComponent(h.ticker)}`}
                      className="min-w-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                    >
                      <span className="text-sm font-medium text-ink hover:underline">{h.ticker}</span>
                      {h.name && h.name !== h.ticker && (
                        <span className="ml-2 truncate text-xs text-ink-muted">{h.name}</span>
                      )}
                    </Link>
                    <span className="shrink-0 text-right text-sm">
                      <Money value={h.valueCad} className="font-medium text-ink" />
                      <span className="block text-xs sm:ml-2 sm:inline">
                        <Money value={h.gainCad} signed tone="auto" />
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </Panel>
      </div>

      <div className="mb-6">
        <Panel title="Recent transactions" href="/transactions" linkLabel="All transactions">
          {transactions.isLoading && <p className="text-sm text-ink-muted">Loading…</p>}
          {transactions.error && <p className="text-sm text-negative">{describeApiError(transactions.error)}</p>}
          {transactions.data && transactions.data.length === 0 && <p className="text-sm text-ink-muted">No transactions yet.</p>}
          {transactions.data && transactions.data.length > 0 && (
            <ul className="divide-y divide-line">
              {transactions.data.map((t) => (
                <li key={t.id} className="flex items-center justify-between gap-3 py-2">
                  <div className="min-w-0">
                    <p className="truncate text-sm text-ink">{t.merchant || t.description}</p>
                    <p className="truncate text-xs text-ink-muted">
                      {formatAccountDate(t.date.slice(0, 10))}
                      {t.category && ` · ${t.category}`}
                      {t.account && ` · ${t.account}`}
                    </p>
                  </div>
                  <Money value={t.amount} currency={t.currency} tone="auto" className="shrink-0 text-sm" />
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      {(accounts.data || positions.data) && (
        <p
          className={cn(
            "flex flex-wrap gap-x-4 gap-y-1 rounded-lg border border-dashed border-line-strong px-4 py-2.5 text-xs text-ink-muted",
          )}
        >
          <span className="sr-only">Data freshness:</span>
          <span>
            Balances: {fresh.current} current
            {fresh.stale > 0 && <span className="text-caution"> · {fresh.stale} stale</span>}
          </span>
          {fresh.oldestPrice && <span>Oldest price: {formatAccountDate(fresh.oldestPrice)}</span>}
          {accounts.data && usdRate != null && (
            <span>
              USD/CAD {usdRate.toFixed(4)}
              {accounts.data.fx.as_of_date && ` (${formatAccountDate(accounts.data.fx.as_of_date)})`}
              {accounts.data.fx.is_stale && <span className="text-caution"> · stale</span>}
            </span>
          )}
        </p>
      )}
    </PageLayout>
  );
}
