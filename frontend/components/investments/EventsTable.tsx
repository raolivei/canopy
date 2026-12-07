import React, { useState } from "react";
import { Trash2 } from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/Button";
import { ConfirmModal } from "@/components/ui/Modal";
import { Money } from "@/components/ui/Money";
import { Table, type ColumnDef } from "@/components/ui/Table";
import { api, describeApiError } from "@/lib/api";
import type { TradeEvent } from "@/utils/investments";

import { Quantity } from "./Quantity";

const SOURCE_LABELS: Record<string, string> = {
  csv: "Trade CSV",
  manual: "By hand",
  wealthsimple: "Wealthsimple",
  questrade: "Questrade",
  coinstats: "CoinStats",
};

/** Broker imports would bring a deleted event back, so only CSV and manual events can be deleted. */
export function deletable(event: TradeEvent): boolean {
  return event.source === "csv" || event.source === "manual";
}

export function EventsTable({ events, showTicker = true }: { events: TradeEvent[]; showTicker?: boolean }) {
  const queryClient = useQueryClient();
  const [pending, setPending] = useState<TradeEvent | null>(null);
  const remove = useMutation({
    mutationFn: (id: number) => api.delete(`/v1/ledger/events/${id}`),
    onSuccess: () => {
      setPending(null);
      queryClient.invalidateQueries({ queryKey: ["investments"] });
    },
  });

  const columns: ColumnDef<TradeEvent>[] = [
    { id: "date", header: "Date", accessorKey: "date", sortable: true },
    { id: "type", header: "Type", accessorKey: "type", sortable: true },
    { id: "account", header: "Account", accessorFn: (e) => e.account ?? "All accounts", sortable: true },
  ];
  if (showTicker) columns.push({ id: "ticker", header: "Security", accessorFn: (e) => e.ticker ?? "—", sortable: true });
  columns.push(
    { id: "quantity", header: "Units", accessorKey: "quantity", cell: (v) => <Quantity value={v} />, align: "right" },
    {
      id: "price",
      header: "Price",
      accessorKey: "price",
      cell: (v, e) => <Money value={v} currency={e.currency} />,
      align: "right",
    },
    {
      id: "amount",
      header: "Amount",
      accessorKey: "amount",
      cell: (v, e) => <Money value={v} currency={e.currency} />,
      align: "right",
    },
    {
      id: "fees",
      header: "Fees",
      accessorKey: "fees",
      cell: (v, e) => (v ? <Money value={v} currency={e.currency} /> : <span className="text-ink-subtle">—</span>),
      align: "right",
    },
    { id: "source", header: "Source", accessorFn: (e) => SOURCE_LABELS[e.source] ?? e.source },
    {
      id: "actions",
      header: "",
      cell: (_, e) =>
        deletable(e) ? (
          <Button
            size="sm"
            variant="ghost"
            ariaLabel={`Delete ${e.type} of ${e.ticker ?? "cash"} on ${e.date}`}
            onClick={() => setPending(e)}
          >
            <Trash2 className="h-4 w-4" aria-hidden="true" />
          </Button>
        ) : null,
    },
  );

  return (
    <>
      <Table data={events} columns={columns} sortable compact pageSize={25} emptyMessage="No events." getRowKey={(e) => e.id} />
      <ConfirmModal
        isOpen={pending !== null}
        onClose={() => {
          setPending(null);
          remove.reset();
        }}
        onConfirm={() => pending && remove.mutate(pending.id)}
        title="Delete this event?"
        confirmText="Delete"
        variant="danger"
        loading={remove.isPending}
      >
        {pending && (
          <p className="text-sm text-ink-muted">
            {pending.type} {pending.ticker ?? ""} on {pending.date} in {pending.account ?? "all accounts"}. Positions,
            average cost and gains are recalculated without it.
          </p>
        )}
        {remove.isError && (
          <p role="alert" className="mt-2 text-sm text-negative">
            {describeApiError(remove.error)}
          </p>
        )}
      </ConfirmModal>
    </>
  );
}
