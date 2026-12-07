import React from "react";

import { Badge } from "@/components/ui/Badge";
import { Money } from "@/components/ui/Money";
import { Table, type ColumnDef } from "@/components/ui/Table";
import type { CostView, RealizedResponse, RealizedRow } from "@/utils/investments";

import { Quantity } from "./Quantity";

/** Sales (and deemed sales in the tax view) with their gains, and the CAD total per tax year. */
export function RealizedGains({ data, view }: { data: RealizedResponse; view: CostView }) {
  const years = Object.entries(data.gains_cad_by_year).sort(([a], [b]) => Number(b) - Number(a));
  const columns: ColumnDef<RealizedRow>[] = [
    { id: "date", header: "Date", accessorKey: "date", sortable: true },
    {
      id: "ticker",
      header: "Security",
      accessorKey: "ticker",
      cell: (v, r) => (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="font-medium text-ink">{v}</span>
          {r.kind !== "sale" && (
            <Badge variant="secondary" size="sm">
              Deemed sale
            </Badge>
          )}
          {r.loss_denied && (
            <Badge variant="warning" size="sm">
              Loss denied
            </Badge>
          )}
        </div>
      ),
      sortable: true,
    },
  ];
  if (view === "account") {
    columns.push({ id: "account", header: "Account", accessorFn: (r) => r.account ?? "—", sortable: true });
  }
  columns.push(
    { id: "quantity", header: "Units", accessorKey: "quantity", cell: (v) => <Quantity value={v} />, align: "right" },
    { id: "proceeds_cad", header: "Proceeds (CAD)", accessorKey: "proceeds_cad", cell: (v) => <Money value={v} />, align: "right" },
    { id: "cost_cad", header: view === "tax" ? "ACB (CAD)" : "Cost (CAD)", accessorKey: "cost_cad", cell: (v) => <Money value={v} />, align: "right" },
    {
      id: "gain_cad",
      header: "Gain (CAD)",
      accessorKey: "gain_cad",
      cell: (v) => <Money value={v} signed tone="auto" />,
      align: "right",
      sortable: true,
    },
  );

  return (
    <div className="space-y-4">
      {years.length > 0 && (
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {years.map(([year, gain]) => (
            <div key={year} className="rounded-lg border border-line bg-surface p-3">
              <dt className="text-xs font-medium uppercase tracking-wide text-ink-subtle">{year}</dt>
              <dd className="mt-1 text-lg font-semibold">
                <Money value={gain} signed tone="auto" placeholder="Unknown" />
              </dd>
            </div>
          ))}
        </dl>
      )}
      {view === "tax" && (
        <p className="text-sm text-ink-muted">
          CRA ACB pooled across non-registered accounts, at Bank of Canada rates: an estimate to check against your
          slips, not a filed figure. A year shows &quot;Unknown&quot; while any of its gains is.
        </p>
      )}
      <Table data={data.realized} columns={columns} sortable compact emptyMessage="No sales in this period." />
    </div>
  );
}
