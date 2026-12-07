import React from "react";

import { Money } from "@/components/ui/Money";
import { Table, type ColumnDef } from "@/components/ui/Table";
import type { IncomeResponse, IncomeRow } from "@/utils/investments";

const columns: ColumnDef<IncomeRow>[] = [
  { id: "date", header: "Date", accessorKey: "date", sortable: true },
  { id: "ticker", header: "Security", accessorFn: (r) => r.ticker ?? "—", sortable: true },
  { id: "account", header: "Account", accessorKey: "account", sortable: true },
  {
    id: "amount",
    header: "Amount",
    accessorKey: "amount",
    cell: (v, r) => <Money value={v} currency={r.currency} />,
    align: "right",
  },
  {
    id: "amount_cad",
    header: "CAD",
    accessorKey: "amount_cad",
    cell: (v) => <Money value={v} />,
    align: "right",
    sortable: true,
  },
];

export function Dividends({ data }: { data: IncomeResponse }) {
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-muted">
        Total <Money value={data.total_cad} className="font-semibold text-ink" />
        {!data.complete && " · some dividends have no CAD rate and are left out of the total"}
      </p>
      <Table data={data.dividends} columns={columns} sortable compact pageSize={25} emptyMessage="No dividends recorded." />
    </div>
  );
}
