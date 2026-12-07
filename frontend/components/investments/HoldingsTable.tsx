import React from "react";
import Link from "next/link";
import { AlertTriangle } from "lucide-react";

import { Badge } from "@/components/ui/Badge";
import { Money } from "@/components/ui/Money";
import { Table, type ColumnDef } from "@/components/ui/Table";
import { useMoney } from "@/hooks/useMoney";
import { accountTypeLabel, costSource, flagLabel, type CostView, type Position } from "@/utils/investments";

import { Quantity } from "./Quantity";

export function holdingHref(ticker: string): string {
  return `/investments/${encodeURIComponent(ticker)}`;
}

function Security({ position }: { position: Position }) {
  const source = costSource(position);
  return (
    <div className="min-w-0">
      <Link
        href={holdingHref(position.ticker)}
        className="font-semibold text-ink hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
      >
        {position.ticker}
      </Link>
      {position.name && position.name !== position.ticker && (
        <p className="max-w-[14rem] truncate text-xs text-ink-muted">{position.name}</p>
      )}
      <div className="mt-1 flex flex-wrap gap-1">
        {source && (
          <Badge variant="outline" size="sm">
            {source}
          </Badge>
        )}
        {position.flags.map((code) => (
          <Badge key={code} variant="warning" size="sm">
            <AlertTriangle className="mr-1 h-3 w-3" aria-hidden="true" />
            {flagLabel(code)}
          </Badge>
        ))}
      </div>
    </div>
  );
}

/** A fraction from the API (0.05 is 5%), shown as a signed percent. */
export function FractionPct({ value }: { value: number | null | undefined }) {
  const { signedPct } = useMoney();
  if (value == null) return <span className="num text-ink-subtle">—</span>;
  return <span className="num">{signedPct(value * 100)}</span>;
}

/**
 * Holdings with everything the ledger knows: units, average cost, price,
 * value, cost, gain and weight. The account view shows each account's own
 * average cost in the security's currency; the tax view shows the CAD ACB pool
 * across non-registered accounts.
 */
export function HoldingsTable({ positions, view }: { positions: Position[]; view: CostView }) {
  const { pct } = useMoney();
  const columns: ColumnDef<Position>[] = [
    {
      id: "security",
      header: "Security",
      accessorFn: (p) => p.ticker,
      cell: (_, p) => <Security position={p} />,
      sortable: true,
    },
  ];
  if (view === "account") {
    columns.push({
      id: "account",
      header: "Account",
      accessorFn: (p) => p.account ?? "",
      cell: (_, p) => (
        <div>
          <p className="text-ink">{p.account ?? "—"}</p>
          <p className="text-xs text-ink-muted">{accountTypeLabel(p.account_type)}</p>
        </div>
      ),
      sortable: true,
    });
  }
  columns.push(
    {
      id: "quantity",
      header: "Units",
      accessorFn: (p) => p.quantity,
      cell: (v) => <Quantity value={v} />,
      align: "right",
      sortable: true,
    },
    {
      id: "average_cost",
      header: view === "tax" ? "ACB / unit" : "Avg cost",
      accessorFn: (p) => (view === "tax" ? p.average_cost_cad : p.average_cost),
      cell: (v, p) => <Money value={v} currency={view === "tax" ? "CAD" : p.currency} />,
      align: "right",
    },
    {
      id: "price",
      header: "Price",
      accessorFn: (p) => p.price,
      cell: (v, p) => (
        <span title={p.price_as_of ? `Price as of ${p.price_as_of}` : "No price"}>
          <Money value={v} currency={p.currency} />
        </span>
      ),
      align: "right",
    },
    {
      id: "market_value_cad",
      header: "Value (CAD)",
      accessorFn: (p) => p.market_value_cad,
      cell: (v) => <Money value={v} className="font-medium text-ink" />,
      align: "right",
      sortable: true,
    },
    {
      id: "cost_cad",
      header: view === "tax" ? "ACB (CAD)" : "Cost (CAD)",
      accessorFn: (p) => p.cost_cad,
      cell: (v) => <Money value={v} />,
      align: "right",
      sortable: true,
    },
    {
      id: "gain",
      header: "Gain (CAD)",
      accessorFn: (p) => p.unrealized_gain_cad,
      cell: (v, p) => (
        <div>
          <Money value={v} signed tone="auto" />
          <p className="text-xs text-ink-muted">
            <FractionPct value={p.unrealized_pct} />
          </p>
        </div>
      ),
      align: "right",
      sortable: true,
    },
    {
      id: "weight",
      header: "Weight",
      accessorFn: (p) => p.weight,
      cell: (v) => (v == null ? <span className="num text-ink-subtle">—</span> : <span className="num">{pct(v * 100, 1)}</span>),
      align: "right",
      sortable: true,
    },
  );
  return (
    <Table
      data={positions}
      columns={columns}
      sortable
      compact
      emptyMessage="No holdings."
      getRowKey={(p) => `${p.account ?? "pool"}:${p.ticker}`}
    />
  );
}
