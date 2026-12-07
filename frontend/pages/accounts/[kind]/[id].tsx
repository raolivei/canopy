import React, { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/router";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";

import PageLayout, { PageHeader } from "@/components/layout/PageLayout";
import { BalanceDate } from "@/components/accounts/BalanceDate";
import { BalanceHistoryChart } from "@/components/accounts/BalanceHistoryChart";
import { UtilizationMeter } from "@/components/accounts/UtilizationMeter";
import { MetricCard } from "@/components/ui/MetricCard";
import { Delta, Money } from "@/components/ui/Money";
import { PeriodSelector } from "@/components/ui/PeriodSelector";
import { SkeletonMetricCard } from "@/components/ui/Skeleton";
import { useMoney } from "@/hooks/useMoney";
import { api, ApiError, describeApiError } from "@/lib/api";
import {
  type Account,
  type AccountDetail,
  type AccountTransaction,
  accountMeta,
  formatAccountDate,
  formatRate,
  isDebt,
} from "@/utils/accounts";
import { cn } from "@/utils/cn";
import { filterByPeriod, PERIOD_CONFIGS, type TimePeriod } from "@/utils/dateFiltering";

const CHART_PERIODS = PERIOD_CONFIGS.filter((p) => ["1m", "3m", "6m", "1y", "all"].includes(p.value));

const isNotFound = (error: unknown) => error instanceof ApiError && error.status === 404;

/** Income adds, expenses subtract; the stored sign is not trusted (calculation contract). */
function TransactionAmount({ tx }: { tx: AccountTransaction }) {
  const amount = Math.abs(tx.amount);
  if (tx.type === "income") return <Money value={amount} currency={tx.currency} signed tone="positive" />;
  if (tx.type === "expense") return <Money value={-amount} currency={tx.currency} tone="negative" />;
  return <Money value={amount} currency={tx.currency} />;
}

function CashMetrics({ account, change }: { account: Account; change: { amount: number; since: string } | null }) {
  const currency = account.currency;
  return (
    <>
      <MetricCard
        label="Balance"
        value={<Money value={account.balance} currency={currency} />}
        hint={<BalanceDate account={account} />}
      />
      <MetricCard
        label="Change"
        value={change ? <Delta amount={change.amount} currency={currency} /> : "—"}
        hint={change ? `Since ${formatAccountDate(change.since)}` : "Needs two dated balances in this period"}
      />
    </>
  );
}

function CreditMetrics({ account }: { account: Account }) {
  const { pct } = useMoney();
  const currency = account.currency;
  const creditBalance = account.balance < 0;
  return (
    <>
      <MetricCard
        label={creditBalance ? "Credit balance" : "Owed"}
        value={<Money value={Math.abs(account.balance)} currency={currency} />}
        hint={<BalanceDate account={account} />}
      />
      <MetricCard
        label="Credit limit"
        value={<Money value={account.credit_limit} currency={currency} />}
        hint={
          account.available_credit == null ? (
            "No limit recorded"
          ) : account.available_credit < 0 ? (
            <>
              <Money value={-account.available_credit} currency={currency} /> over the limit
            </>
          ) : (
            <>
              <Money value={account.available_credit} currency={currency} /> available
            </>
          )
        }
      />
      <MetricCard
        label="Utilization"
        value={account.utilization != null ? pct(account.utilization * 100, 0) : "—"}
        delta={
          account.utilization != null ? (
            <UtilizationMeter ratio={account.utilization} label="Credit used" className="mt-1" />
          ) : undefined
        }
        hint={account.utilization != null ? undefined : "Needs a credit limit"}
      />
      <MetricCard
        label="Next payment"
        value={account.next_payment_due ? formatAccountDate(account.next_payment_due) : "—"}
        hint={
          account.minimum_payment != null ? (
            <>
              Minimum <Money value={account.minimum_payment} currency={currency} />
            </>
          ) : (
            "No due date recorded"
          )
        }
      />
      <MetricCard
        label="Last statement"
        value={<Money value={account.last_statement_balance} currency={currency} />}
        hint={account.last_statement_date ? formatAccountDate(account.last_statement_date) : "No statement recorded"}
      />
      <MetricCard label="APR" value={account.apr != null ? formatRate(account.apr) : "—"} />
    </>
  );
}

function LoanMetrics({ account }: { account: Account }) {
  const { pct } = useMoney();
  const currency = account.currency;
  const payment = account.fixed_payment ?? account.minimum_payment;
  const principal = account.original_principal;
  const paidOff = principal && principal > 0 ? Math.min(Math.max((principal - account.balance) / principal, 0), 1) : null;
  return (
    <>
      <MetricCard
        label="Owed"
        value={<Money value={account.balance} currency={currency} />}
        hint={<BalanceDate account={account} />}
      />
      <MetricCard label="APR" value={account.apr != null ? formatRate(account.apr) : "—"} />
      <MetricCard
        label="Payment"
        value={<Money value={payment} currency={currency} />}
        hint={account.next_payment_due ? `Next due ${formatAccountDate(account.next_payment_due)}` : "No due date recorded"}
      />
      <MetricCard
        label="Original amount"
        value={<Money value={principal} currency={currency} />}
        hint={paidOff != null ? `${pct(paidOff * 100, 0)} paid off` : undefined}
      />
    </>
  );
}

export default function AccountDetailPage() {
  const router = useRouter();
  const kind = typeof router.query.kind === "string" ? router.query.kind : undefined;
  const id = typeof router.query.id === "string" ? router.query.id : undefined;
  const validPath = (kind === "asset" || kind === "liability") && !!id && /^\d+$/.test(id);
  const [period, setPeriod] = useState<TimePeriod>("1y");

  const { data, isLoading, error } = useQuery({
    queryKey: ["account", kind, id],
    queryFn: () => api.get<AccountDetail>(`/v1/accounts/${kind}/${id}`),
    // ``router.query`` is empty until the router is ready.
    enabled: router.isReady && validPath,
    retry: (failures, err) => !isNotFound(err) && failures < 2,
  });

  const account = data?.account;
  const points = useMemo(
    () => filterByPeriod(data?.history ?? [], (p) => p.as_of, period),
    [data, period],
  );
  const change =
    points.length >= 2 ? { amount: points[points.length - 1].balance - points[0].balance, since: points[0].as_of } : null;
  const notFound = (router.isReady && !validPath) || isNotFound(error);
  const debt = account ? isDebt(account.kind) : false;
  const meta = account ? accountMeta(account, true) : undefined;
  const metricColumns =
    account?.kind === "loan" ? "lg:grid-cols-4" : debt ? "lg:grid-cols-3" : ""; // 4 loan, 6 credit, 2 cash cards

  return (
    <PageLayout title={account?.name ?? "Account"} description={meta}>
      <Link
        href="/accounts"
        className="mb-4 inline-flex items-center gap-1.5 rounded text-sm text-ink-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />
        Accounts
      </Link>

      {notFound && (
        <div className="rounded-lg border border-line bg-surface p-10 text-center">
          <h1 className="mb-2 text-lg font-semibold text-ink">Account not found</h1>
          <p className="text-ink-muted">It may have been closed, or the link is out of date.</p>
        </div>
      )}

      {!notFound && error && (
        <div role="alert" className="rounded-lg border border-line bg-surface p-4 text-sm text-negative">
          {describeApiError(error)}
        </div>
      )}

      {!notFound && isLoading && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <SkeletonMetricCard key={i} />
          ))}
        </div>
      )}

      {account && data && (
        <>
          <PageHeader title={account.name} description={meta} />

          <div className={cn("grid grid-cols-2 gap-3", metricColumns)}>
            {account.kind === "loan" ? (
              <LoanMetrics account={account} />
            ) : debt ? (
              <CreditMetrics account={account} />
            ) : (
              <CashMetrics account={account} change={change} />
            )}
          </div>

          <section aria-labelledby="balance-history" className="mt-6 rounded-lg border border-line bg-surface p-4 sm:p-5">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <h2 id="balance-history" className="text-base font-semibold text-ink">
                {debt ? "Amount owed over time" : "Balance over time"}
              </h2>
              {data.history.length > 0 && (
                <PeriodSelector selectedPeriod={period} onPeriodChange={setPeriod} periods={CHART_PERIODS} />
              )}
            </div>
            {data.history.length === 0 ? (
              <p className="py-12 text-center text-sm text-ink-muted">
                No balance history yet. Balances appear here as statements are imported.
              </p>
            ) : points.length === 0 ? (
              <p className="py-12 text-center text-sm text-ink-muted">No balances in this period.</p>
            ) : (
              <div className="h-64">
                <BalanceHistoryChart points={points} currency={account.currency} seriesLabel={debt ? "Owed" : "Balance"} />
              </div>
            )}
          </section>

          <section aria-labelledby="recent-transactions" className="mt-6 rounded-lg border border-line bg-surface">
            <h2 id="recent-transactions" className="border-b border-line px-4 py-3 text-base font-semibold text-ink sm:px-5">
              Recent transactions
            </h2>
            {data.recent_transactions.length === 0 ? (
              <p className="px-4 py-8 text-center text-sm text-ink-muted sm:px-5">
                No transactions recorded for this account.
              </p>
            ) : (
              <ul className="divide-y divide-line">
                {data.recent_transactions.map((tx, i) => (
                  <li key={tx.id ?? `${tx.date}-${i}`} className="flex items-center justify-between gap-4 px-4 py-3 sm:px-5">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-ink">{tx.merchant || tx.description}</p>
                      <p className="truncate text-xs text-ink-subtle">
                        {formatAccountDate(tx.date)}
                        {tx.category ? ` · ${tx.category}` : ""}
                      </p>
                    </div>
                    <span className="shrink-0 text-sm font-medium">
                      <TransactionAmount tx={tx} />
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </PageLayout>
  );
}
