import React, { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/router";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowRight,
  Building2,
  CreditCard,
  Gauge,
  Landmark,
  PiggyBank,
  Scale,
  UploadCloud,
  Wallet,
} from "lucide-react";

import PageLayout, { PageHeader } from "@/components/layout/PageLayout";
import { CurrencyViewToggle } from "@/components/CurrencyViewToggle";
import { BalanceDate } from "@/components/accounts/BalanceDate";
import { UtilizationMeter } from "@/components/accounts/UtilizationMeter";
import { Button } from "@/components/ui/Button";
import { MetricCard } from "@/components/ui/MetricCard";
import { Money } from "@/components/ui/Money";
import { SkeletonMetricCard } from "@/components/ui/Skeleton";
import { convertForView, useCurrencyView, viewCurrency, type CurrencyView } from "@/hooks/useCurrencyView";
import { useMoney } from "@/hooks/useMoney";
import { api, describeApiError } from "@/lib/api";
import {
  type Account,
  type AccountKind,
  type AccountsResponse,
  accountHref,
  accountMeta,
  cardUtilization,
  countsInView,
  formatAccountDate,
  formatRate,
  groupByInstitution,
  groupByType,
  isDebt,
  kindLabel,
  netInView,
  sumInView,
  totalsForView,
} from "@/utils/accounts";
import { cn } from "@/utils/cn";

const KIND_ICON: Record<AccountKind, React.ComponentType<{ className?: string }>> = {
  checking: Building2,
  savings: PiggyBank,
  cash: Wallet,
  credit: CreditCard,
  line_of_credit: CreditCard,
  loan: Landmark,
};

type GroupBy = "type" | "institution";

const GROUP_OPTIONS: { value: GroupBy; label: string }[] = [
  { value: "type", label: "Type" },
  { value: "institution", label: "Institution" },
];

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

/** Utilization, payment due and APR for cards, lines of credit and loans. */
function CreditDetails({ account }: { account: Account }) {
  const { pct } = useMoney();
  const currency = account.currency || "CAD";
  const payment = account.kind === "loan" ? account.fixed_payment ?? account.minimum_payment : account.minimum_payment;
  const due = account.next_payment_due ? (
    <span>
      Due {formatAccountDate(account.next_payment_due)}
      {payment != null && (
        <>
          {" · "}
          {account.kind === "loan" ? "" : "min "}
          <Money value={payment} currency={currency} />
        </>
      )}
    </span>
  ) : null;

  if (account.utilization != null && account.credit_limit != null) {
    return (
      <div className="space-y-1.5">
        <div className="flex items-baseline justify-between gap-2 text-xs text-ink-muted">
          <span>{pct(account.utilization * 100, 0)} used</span>
          <span>
            of <Money value={account.credit_limit} currency={currency} />
          </span>
        </div>
        <UtilizationMeter ratio={account.utilization} label={`${account.name} credit used`} />
        {due && <p className="text-xs text-ink-subtle">{due}</p>}
      </div>
    );
  }

  const apr = account.apr != null ? <span>APR {formatRate(account.apr)}</span> : null;
  if (!due && !apr) return null;
  // Separate items rather than "·" separators, so a wrap never strands a dot.
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-ink-subtle md:flex-col">
      {due}
      {apr}
    </div>
  );
}

interface AccountRowProps {
  account: Account;
  view: CurrencyView;
  rate: number | null;
  showKind: boolean;
}

function AccountRow({ account, view, rate, showKind }: AccountRowProps) {
  const Icon = KIND_ICON[account.kind];
  const currency = (account.currency || "CAD").toUpperCase();
  const displayCurrency = viewCurrency(view);
  const counted = countsInView(account, view);
  const combined = view === "COMBINED_CAD" || view === "COMBINED_USD";
  const creditBalance = isDebt(account.kind) && account.balance < 0;
  const meta = accountMeta(account, showKind) || kindLabel(account);

  return (
    <Link
      href={accountHref(account)}
      className={cn(
        "grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 px-4 py-3 transition-colors",
        "hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand",
        "md:grid-cols-[minmax(0,1fr)_13rem_10rem]",
      )}
    >
      <div className={cn("flex min-w-0 items-center gap-3", !counted && "opacity-60")}>
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-muted text-ink-muted">
          <Icon className="h-4 w-4" aria-hidden="true" />
        </span>
        <div className="min-w-0">
          <p className="break-words font-medium text-ink md:truncate">{account.name}</p>
          <p className="break-words text-sm text-ink-muted md:truncate">{meta}</p>
          <BalanceDate account={account} className="text-xs text-ink-subtle" />
        </div>
      </div>

      <div className={cn("order-2 text-right md:order-3", !counted && "opacity-60")}>
        <Money
          value={creditBalance ? -account.balance : account.balance}
          currency={currency}
          className="font-semibold text-ink"
        />
        {creditBalance && <p className="text-xs text-ink-subtle">Credit balance</p>}
        {counted && combined && currency !== displayCurrency && (
          <p className="text-xs text-ink-subtle">
            ≈ <Money value={convertForView(account.balance, currency, view, rate)} currency={displayCurrency} />
          </p>
        )}
        {!counted && <p className="text-xs text-ink-subtle">Not in the {displayCurrency} view</p>}
      </div>

      <div className={cn("order-3 col-span-2 min-w-0 md:order-2 md:col-span-1", !counted && "opacity-60")}>
        {isDebt(account.kind) && <CreditDetails account={account} />}
      </div>
    </Link>
  );
}

export default function Accounts() {
  const router = useRouter();
  const { view: selectedView } = useCurrencyView();
  const { pct } = useMoney();
  const [groupBy, setGroupBy] = useState<GroupBy>("type");
  const { data, isLoading, error } = useQuery({
    queryKey: ["accounts"],
    queryFn: () => api.get<AccountsResponse>("/v1/accounts/"),
  });

  const accounts = useMemo(() => data?.accounts ?? [], [data]);
  const rate = data?.fx?.source === "display_fallback_usdcad" ? null : data?.fx?.usd_cad_rate ?? null;
  const displayCurrency = viewCurrency(selectedView);
  const nativeOnly = selectedView.startsWith("COMBINED") && (!rate || rate <= 0);
  const view = nativeOnly ? displayCurrency : selectedView;
  const totals = data ? totalsForView(data, view) : undefined;
  const utilization = useMemo(() => cardUtilization(accounts, view, rate), [accounts, view, rate]);
  const sections = useMemo(
    () => (groupBy === "type" ? groupByType(accounts) : groupByInstitution(accounts)),
    [accounts, groupBy],
  );
  const cashCount = accounts.filter((a) => !isDebt(a.kind)).length;
  const debtCount = accounts.length - cashCount;
  const goToImport = () => router.push("/import");

  return (
    <PageLayout title="Accounts" description="Cash, credit cards and loans in one place.">
      <PageHeader
        title="Accounts"
        description="Cash, credit cards and loans in one place. Investments have their own page."
        actions={
          <div className="flex flex-wrap items-center gap-3">
            <CurrencyViewToggle />
            <Button variant="primary" leftIcon={<UploadCloud className="h-4 w-4" />} onClick={goToImport}>
              Import statements
            </Button>
          </div>
        }
      />

      {isLoading && (
        <div className="mb-8 grid grid-cols-1 gap-3 min-[380px]:grid-cols-2 lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <SkeletonMetricCard key={i} />
          ))}
        </div>
      )}

      {error && (
        <div role="alert" className="mb-6 rounded-lg border border-line bg-surface p-4 text-sm text-negative">
          {describeApiError(error)}
        </div>
      )}

      {data && nativeOnly && accounts.some((a) => a.currency !== displayCurrency) && (
        <p role="status" className="mb-4 text-sm text-caution">
          No exchange rate is available. Totals and card utilization include only {displayCurrency} accounts.
        </p>
      )}
      {totals && accounts.length > 0 && (
        <div className="mb-8 grid grid-cols-1 gap-3 min-[380px]:grid-cols-2 lg:grid-cols-4">
          <MetricCard
            label="Cash"
            value={<Money value={totals.cash} currency={displayCurrency} />}
            hint={plural(cashCount, "account")}
            icon={Wallet}
          />
          <MetricCard
            label="Owed"
            value={<Money value={totals.debt} currency={displayCurrency} />}
            hint={debtCount > 0 ? "Cards, lines of credit and loans" : "No debts recorded"}
            icon={CreditCard}
          />
          <MetricCard
            label="Net"
            value={<Money value={totals.net} currency={displayCurrency} tone="auto" />}
            hint="Cash minus what you owe"
            icon={Scale}
          />
          <MetricCard
            label="Card utilization"
            value={utilization ? pct(utilization.ratio * 100, 0) : "—"}
            hint={
              utilization ? (
                <>
                  <Money value={utilization.owed} currency={displayCurrency} /> of{" "}
                  <Money value={utilization.limit} currency={displayCurrency} />
                </>
              ) : (
                "No card limits recorded"
              )
            }
            icon={Gauge}
          />
        </div>
      )}

      {!isLoading && !error && accounts.length === 0 && (
        <div className="rounded-lg border border-line bg-surface p-10 text-center">
          <span className="mb-4 inline-flex rounded-xl bg-muted p-3">
            <Wallet className="h-8 w-8 text-ink-subtle" aria-hidden="true" />
          </span>
          <h2 className="mb-2 text-lg font-semibold text-ink">No accounts yet</h2>
          <p className="mx-auto mb-6 max-w-md text-ink-muted">
            Import a Wealthsimple statement or a Monarch export and Canopy creates your chequing, credit card and loan
            accounts.
          </p>
          <Button variant="primary" leftIcon={<UploadCloud className="h-4 w-4" />} onClick={goToImport}>
            Import statements
          </Button>
        </div>
      )}

      {accounts.length > 0 && (
        <>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-ink-muted">{plural(accounts.length, "account")}</p>
            <div role="group" aria-label="Group accounts by" className="inline-flex rounded-lg bg-muted p-0.5">
              {GROUP_OPTIONS.map((option) => (
                <button
                  key={option.value}
                  type="button"
                  aria-pressed={groupBy === option.value}
                  onClick={() => setGroupBy(option.value)}
                  className={cn(
                    "rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
                    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
                    groupBy === option.value ? "bg-surface text-ink shadow-xs" : "text-ink-muted hover:text-ink",
                  )}
                >
                  {option.label}
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-8">
            {sections.map((section) => {
              const headingId = `accounts-${section.key.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}`;
              const total =
                section.totalKind === "net"
                  ? netInView(section.accounts, view, rate)
                  : sumInView(section.accounts, view, rate);
              return (
                <section key={section.key} aria-labelledby={headingId}>
                  <div className="mb-3 flex items-end justify-between gap-4">
                    <div className="min-w-0">
                      <h2 id={headingId} className="text-base font-semibold text-ink">
                        {section.title}
                      </h2>
                      <p className="text-sm text-ink-muted">
                        {section.description ?? plural(section.accounts.length, "account")}
                      </p>
                    </div>
                    <p className="shrink-0 text-right text-sm text-ink-muted">
                      <span className="mr-1.5 text-xs uppercase tracking-wide text-ink-subtle">
                        {section.totalKind === "net" ? "Net" : "Total"}
                      </span>
                      <Money
                        value={total}
                        currency={displayCurrency}
                        tone={section.totalKind === "net" ? "auto" : "none"}
                        className={cn("font-medium", section.totalKind === "total" && "text-ink")}
                      />
                    </p>
                  </div>
                  <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-surface">
                    {section.accounts.map((account) => (
                      <li key={account.id}>
                        <AccountRow account={account} view={view} rate={rate} showKind={groupBy === "institution"} />
                      </li>
                    ))}
                  </ul>
                </section>
              );
            })}
          </div>

          <Link
            href="/investments"
            className={cn(
              "mt-8 flex items-center justify-between gap-3 rounded-lg border border-dashed border-line-strong px-4 py-3",
              "text-sm text-ink-muted transition-colors hover:bg-muted/60 hover:text-ink",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
            )}
          >
            <span>Holdings, average cost and gains are on Investments</span>
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </>
      )}
    </PageLayout>
  );
}
