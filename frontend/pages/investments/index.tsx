import React, { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Coins, Landmark, Plus, RefreshCw, Scale, TrendingUp, UploadCloud } from "lucide-react";
import { useRouter } from "next/router";

import PageLayout, { PageHeader } from "@/components/layout/PageLayout";
import { AllocationBars } from "@/components/investments/AllocationBars";
import { Dividends } from "@/components/investments/Dividends";
import { EventsTable } from "@/components/investments/EventsTable";
import { FractionPct, HoldingsTable } from "@/components/investments/HoldingsTable";
import { LedgerImport } from "@/components/investments/LedgerImport";
import { ManualEventModal } from "@/components/investments/ManualEventModal";
import { NeedsAttention } from "@/components/investments/NeedsAttention";
import { RealizedGains } from "@/components/investments/RealizedGains";
import { Segmented } from "@/components/investments/Segmented";
import { ValueHistoryChart } from "@/components/investments/ValueHistoryChart";
import { Button } from "@/components/ui/Button";
import { MetricCard } from "@/components/ui/MetricCard";
import { Money } from "@/components/ui/Money";
import { PageHero } from "@/components/ui/PageHero";
import { SkeletonMetricCard, SkeletonTable } from "@/components/ui/Skeleton";
import { UnderlineTabs } from "@/components/ui/Tabs";
import { api, describeApiError } from "@/lib/api";
import {
  allocation,
  balanceOnlyInvestments,
  groupPositions,
  unvalued,
  type CostView,
  type GroupBy,
  type IncomeResponse,
  type InvestmentAccount,
  type PositionsResponse,
  type RealizedResponse,
  type TimelineResponse,
  type TradeEvent,
} from "@/utils/investments";

type Tab = "holdings" | "allocation" | "realized" | "dividends" | "activity";

const TABS: { value: Tab; label: string }[] = [
  { value: "holdings", label: "Holdings" },
  { value: "allocation", label: "Allocation" },
  { value: "realized", label: "Realized gains" },
  { value: "dividends", label: "Dividends" },
  { value: "activity", label: "Activity" },
];

const VIEW_OPTIONS: { value: CostView; label: string }[] = [
  { value: "account", label: "Per account" },
  { value: "tax", label: "Tax (ACB)" },
];

const THIS_YEAR = new Date().getFullYear();
const YEAR_OPTIONS = ["all", ...Array.from({ length: 6 }, (_, i) => String(THIS_YEAR - i))];

function YearSelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <label className="flex items-center gap-2 text-sm text-ink-muted">
      Year
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="rounded-md border border-line bg-surface px-2 py-1.5 text-sm text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
      >
        {YEAR_OPTIONS.map((y) => (
          <option key={y} value={y}>
            {y === "all" ? "All years" : y}
          </option>
        ))}
      </select>
    </label>
  );
}

function ErrorNote({ error }: { error: unknown }) {
  return (
    <div role="alert" className="rounded-lg border border-line bg-surface p-4 text-sm text-negative">
      {describeApiError(error)}
    </div>
  );
}

export default function InvestmentsPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<Tab>("holdings");
  const [view, setView] = useState<CostView>("account");
  const [groupBy, setGroupBy] = useState<GroupBy>("none");
  const [year, setYear] = useState<string>(String(THIS_YEAR));
  const [adding, setAdding] = useState(false);
  const yearParam = year === "all" ? undefined : year;

  // The hero, allocation and metrics always use the per-account view: every account, registered or not.
  const positions = useQuery({
    queryKey: ["investments", "positions", "account"],
    queryFn: () => api.get<PositionsResponse>("/v1/portfolio/positions", { query: { view: "account" } }),
  });
  const taxPositions = useQuery({
    queryKey: ["investments", "positions", "tax"],
    queryFn: () => api.get<PositionsResponse>("/v1/portfolio/positions", { query: { view: "tax" } }),
    enabled: view === "tax",
  });
  const timeline = useQuery({
    queryKey: ["investments", "timeline"],
    queryFn: () => api.get<TimelineResponse>("/v1/networth/timeline"),
  });
  const taxThisYear = useQuery({
    queryKey: ["investments", "realized", "tax", String(THIS_YEAR)],
    queryFn: () => api.get<RealizedResponse>("/v1/portfolio/realized", { query: { view: "tax", year: THIS_YEAR } }),
  });
  const incomeThisYear = useQuery({
    queryKey: ["investments", "income", String(THIS_YEAR)],
    queryFn: () => api.get<IncomeResponse>("/v1/portfolio/income", { query: { year: THIS_YEAR } }),
  });
  const realized = useQuery({
    queryKey: ["investments", "realized", view, year],
    queryFn: () => api.get<RealizedResponse>("/v1/portfolio/realized", { query: { view, year: yearParam } }),
    enabled: tab === "realized",
  });
  const income = useQuery({
    queryKey: ["investments", "income", year],
    queryFn: () => api.get<IncomeResponse>("/v1/portfolio/income", { query: { year: yearParam } }),
    enabled: tab === "dividends",
  });
  const events = useQuery({
    queryKey: ["investments", "events"],
    queryFn: () => api.get<TradeEvent[]>("/v1/ledger/events", { query: { limit: 1000 } }),
    enabled: tab === "activity",
  });
  const accounts = useQuery({
    queryKey: ["investments", "accounts"],
    queryFn: () => api.get<InvestmentAccount[]>("/v1/ledger/accounts"),
  });

  const refreshPrices = useMutation({
    mutationFn: () => api.post("/v1/portfolio/prices/refresh"),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["investments"] }),
  });

  const data = positions.data;
  const shown = view === "tax" ? taxPositions.data : data;
  const groups = useMemo(() => groupPositions(shown?.positions ?? [], groupBy), [shown, groupBy]);
  const missing = useMemo(() => unvalued(data?.positions ?? []), [data]);
  const points = timeline.data?.points ?? [];
  const balanceOnly = balanceOnlyInvestments(points);
  const hasHoldings = (data?.positions.length ?? 0) > 0;
  const groupOptions: { value: GroupBy; label: string }[] = [
    { value: "none", label: "None" },
    ...(view === "account" ? [{ value: "account" as GroupBy, label: "Account" }] : []),
    { value: "class", label: "Class" },
    { value: "currency", label: "Currency" },
  ];
  const taxGain = taxThisYear.data?.gains_cad_by_year[String(THIS_YEAR)];

  return (
    <PageLayout title="Investments" description="Holdings, average cost, gains and income from the trade ledger.">
      <PageHeader
        title="Investments"
        description="Holdings, average cost, gains and income, from every broker and CoinStats."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="secondary"
              leftIcon={<RefreshCw className="h-4 w-4" />}
              onClick={() => refreshPrices.mutate()}
              loading={refreshPrices.isPending}
              loadingText="Refreshing"
            >
              Refresh prices
            </Button>
            <Button variant="primary" leftIcon={<Plus className="h-4 w-4" />} onClick={() => setAdding(true)}>
              Add event
            </Button>
          </div>
        }
      />

      {positions.isLoading && (
        <div className="mb-8 grid grid-cols-1 gap-3 min-[380px]:grid-cols-2 lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <SkeletonMetricCard key={i} />
          ))}
        </div>
      )}
      {positions.error && <ErrorNote error={positions.error} />}
      {timeline.error && <ErrorNote error={timeline.error} />}
      {refreshPrices.isError && <ErrorNote error={refreshPrices.error} />}

      {data && !hasHoldings && (
        <div className="rounded-lg border border-line bg-surface p-10 text-center">
          <span className="mb-4 inline-flex rounded-xl bg-muted p-3">
            <TrendingUp className="h-8 w-8 text-ink-subtle" aria-hidden="true" />
          </span>
          <h2 className="mb-2 text-lg font-semibold text-ink">No holdings in the ledger yet</h2>
          <p className="mx-auto mb-6 max-w-md text-ink-muted">
            Import Wealthsimple statements, sync Questrade or CoinStats, or import a trade CSV from any broker. Average
            cost and gains follow from the trades.
          </p>
          <div className="flex flex-wrap justify-center gap-2">
            <Button variant="primary" leftIcon={<UploadCloud className="h-4 w-4" />} onClick={() => router.push("/import")}>
              Import statements
            </Button>
            <Button variant="secondary" onClick={() => setTab("activity")}>
              Import a trade CSV
            </Button>
          </div>
        </div>
      )}

      {data && hasHoldings && (
        <>
          <PageHero
            label="Market value"
            value={<Money value={data.positions.some((p) => p.market_value_cad != null) ? data.totals.market_value_cad : null} />}
            delta={
              data.totals.unrealized_gain_cad != null && (
                <span className="inline-flex items-center gap-1.5">
                  <Money value={data.totals.unrealized_gain_cad} signed tone="auto" />
                  <span className="text-ink-subtle">
                    (<FractionPct value={data.totals.unrealized_pct} />)
                  </span>
                  <span>unrealized</span>
                </span>
              )
            }
            hint={
              <>
                {data.source} · as of {data.as_of}
                {!data.totals.complete && missing.length > 0 && ` · ${missing.join(", ")} not valued (no price or rate)`}
              </>
            }
            className="mb-6"
          >
            {points.length > 1 ? (
              <figure className="h-64">
                <figcaption className="sr-only">Investments at each month end, in CAD</figcaption>
                <ValueHistoryChart points={points} />
              </figure>
            ) : timeline.isLoading || timeline.error ? null : (
              <p className="text-sm text-ink-muted">
                History appears once the daily job has stored closing prices (one point per month end).
              </p>
            )}
          </PageHero>

          <div className="mb-6 grid grid-cols-1 gap-3 min-[380px]:grid-cols-2 lg:grid-cols-4">
            <MetricCard
              label="Cost"
              value={<Money value={data.positions.some((p) => p.cost_cad != null) ? data.totals.cost_cad : null} />}
              hint={data.totals.complete ? "Fees included, in CAD" : "Known costs only"}
              icon={Scale}
            />
            <MetricCard
              label={`Taxable gains ${THIS_YEAR}`}
              value={<Money value={taxGain} signed tone="auto" placeholder={taxThisYear.isLoading ? "…" : "Unknown"} />}
              hint="ACB estimate, non-registered"
              icon={Landmark}
            />
            <MetricCard
              label={`Dividends ${THIS_YEAR}`}
              value={<Money value={incomeThisYear.data?.total_cad} />}
              hint={incomeThisYear.data && !incomeThisYear.data.complete ? "Some without a CAD rate" : "In CAD"}
              icon={Coins}
            />
            <MetricCard
              label="Balance-only accounts"
              value={<Money value={balanceOnly} />}
              hint="Account balances the ledger doesn't value, e.g. fixed income or uninvested cash"
              icon={TrendingUp}
            />
          </div>

          <div className="mb-6">
            <NeedsAttention flags={data.flags} />
          </div>
        </>
      )}

      {data && (
        <>
          <UnderlineTabs
            tabs={TABS}
            activeTab={tab}
            onTabChange={(v) => setTab(v as Tab)}
            className="mb-4 overflow-x-auto whitespace-nowrap"
          />

          {(tab === "holdings" || tab === "realized") && (
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <Segmented
                label="Cost view"
                options={VIEW_OPTIONS}
                value={view}
                onChange={(v) => {
                  setView(v);
                  if (v === "tax" && groupBy === "account") setGroupBy("none");
                }}
              />
              {tab === "holdings" && (
                <Segmented label="Group holdings by" options={groupOptions} value={groupBy} onChange={setGroupBy} />
              )}
              {tab === "realized" && <YearSelect value={year} onChange={setYear} />}
            </div>
          )}

          {tab === "holdings" && (
            <div className="space-y-6">
              {view === "tax" && (
                <p className="text-sm text-ink-muted">
                  One CRA adjusted cost base per security, pooled across non-registered accounts and converted to CAD at
                  each trade&apos;s Bank of Canada rate. Registered accounts are left out.
                </p>
              )}
              {view === "tax" && taxPositions.isLoading && <SkeletonTable rows={6} columns={6} />}
              {view === "tax" && taxPositions.error && <ErrorNote error={taxPositions.error} />}
              {shown &&
                groups.map((group) => (
                  <section key={group.key || "all"} aria-label={group.key || "All holdings"}>
                    {group.key && (
                      <div className="mb-2 flex items-end justify-between gap-3">
                        <h2 className="text-base font-semibold text-ink">{group.key}</h2>
                        <Money
                          value={group.marketValueCad}
                          className="text-sm font-medium text-ink"
                          placeholder="—"
                        />
                      </div>
                    )}
                    <div className="overflow-hidden rounded-lg border border-line bg-surface">
                      <HoldingsTable positions={group.positions} view={view} />
                    </div>
                  </section>
                ))}
              {shown && shown.fx_rates.length > 0 && (
                <p className="text-xs text-ink-subtle">
                  CAD at Bank of Canada rates:{" "}
                  {shown.fx_rates.map((r) => `${r.currency} ${r.rate} (${r.as_of})`).join(", ")}.
                </p>
              )}
            </div>
          )}

          {tab === "allocation" && (
            <div className="grid gap-6 lg:grid-cols-3">
              {(
                [
                  ["class", "By asset class"],
                  ["account", "By account"],
                  ["currency", "By currency"],
                ] as const
              ).map(([by, title]) => (
                <section key={by} className="rounded-lg border border-line bg-surface p-4" aria-labelledby={`alloc-${by}`}>
                  <h2 id={`alloc-${by}`} className="mb-3 text-base font-semibold text-ink">
                    {title}
                  </h2>
                  <AllocationBars slices={allocation(data.positions, by)} label={title} />
                </section>
              ))}
              {missing.length > 0 && (
                <p className="text-sm text-ink-muted lg:col-span-3">Not included (no price or rate): {missing.join(", ")}.</p>
              )}
            </div>
          )}

          {tab === "realized" && (
            <>
              {realized.isLoading && <SkeletonTable rows={6} columns={6} />}
              {realized.error && <ErrorNote error={realized.error} />}
              {realized.data && <RealizedGains data={realized.data} view={view} />}
            </>
          )}

          {tab === "dividends" && (
            <>
              <div className="mb-4 flex justify-end">
                <YearSelect value={year} onChange={setYear} />
              </div>
              {income.isLoading && <SkeletonTable rows={6} columns={5} />}
              {income.error && <ErrorNote error={income.error} />}
              {income.data && <Dividends data={income.data} />}
            </>
          )}

          {tab === "activity" && (
            <div className="space-y-6">
              <LedgerImport />
              <section aria-labelledby="ledger-events">
                <div className="mb-2 flex items-end justify-between gap-3">
                  <h2 id="ledger-events" className="text-base font-semibold text-ink">
                    Ledger events
                  </h2>
                  <Button size="sm" variant="secondary" leftIcon={<Plus className="h-4 w-4" />} onClick={() => setAdding(true)}>
                    Add event
                  </Button>
                </div>
                {events.isLoading && <SkeletonTable rows={8} columns={8} />}
                {events.error && <ErrorNote error={events.error} />}
                {events.data && (
                  <div className="overflow-hidden rounded-lg border border-line bg-surface">
                    <EventsTable events={events.data} />
                  </div>
                )}
              </section>
            </div>
          )}
        </>
      )}

      <ManualEventModal isOpen={adding} onClose={() => setAdding(false)} accounts={accounts.data ?? []} />
    </PageLayout>
  );
}
