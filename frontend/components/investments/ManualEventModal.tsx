import React, { useState } from "react";
import { format } from "date-fns";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";
import { ApiError, api, describeApiError } from "@/lib/api";
import {
  ACCOUNT_TYPES,
  ASSET_TYPES,
  EVENT_TYPES,
  accountTypeLabel,
  draftToPayload,
  emptyDraft,
  fieldsFor,
  type InvestmentAccount,
  type ManualEventDraft,
} from "@/utils/investments";

const inputClass =
  "mt-1 block w-full rounded-md border border-line bg-surface px-2.5 py-2 text-sm text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand";

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm font-medium text-ink-muted">
      {label}
      {children}
    </label>
  );
}

function errorsOf(error: unknown): string[] {
  if (error instanceof ApiError && Array.isArray(error.detail) && error.detail.every((d) => typeof d === "string")) {
    return error.detail as string[];
  }
  return [describeApiError(error)];
}

interface ManualEventModalProps {
  isOpen: boolean;
  onClose: () => void;
  accounts: InvestmentAccount[];
}

/** One ledger event by hand, with the same rules as a CSV row. */
export function ManualEventModal({ isOpen, onClose, accounts }: ManualEventModalProps) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<ManualEventDraft>(() => emptyDraft(format(new Date(), "yyyy-MM-dd")));
  const [warnings, setWarnings] = useState<string[]>([]);
  const used = fieldsFor(draft.type);
  const known = accounts.some((a) => a.label === draft.account.trim());
  const set = (field: keyof ManualEventDraft) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setDraft((d) => ({ ...d, [field]: e.target.value }));

  const save = useMutation({
    mutationFn: () => api.post<{ warnings: string[] }>("/v1/ledger/events", draftToPayload(draft)),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["investments"] });
      setWarnings(result.warnings);
      if (result.warnings.length === 0) close();
    },
  });

  function close() {
    save.reset();
    setWarnings([]);
    setDraft(emptyDraft(format(new Date(), "yyyy-MM-dd")));
    onClose();
  }

  return (
    <Modal
      isOpen={isOpen}
      onClose={close}
      title="Add a ledger event"
      description="A trade, dividend, transfer or split the imports don't have. Amounts in the event's own currency."
      size="lg"
      footer={
        <>
          <Button variant="secondary" onClick={close}>
            {warnings.length ? "Done" : "Cancel"}
          </Button>
          {!warnings.length && (
            <Button variant="primary" type="submit" form="manual-event" loading={save.isPending}>
              Add event
            </Button>
          )}
        </>
      }
    >
      {warnings.length > 0 ? (
        <div role="status" className="space-y-2 text-sm">
          <p className="font-medium text-ink">Added, with notes:</p>
          {warnings.map((w) => (
            <p key={w} className="text-ink-muted">
              {w}
            </p>
          ))}
        </div>
      ) : (
        <form
          id="manual-event"
          className="grid grid-cols-1 gap-3 sm:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field label="Type">
            <select className={inputClass} value={draft.type} onChange={set("type")}>
              {EVENT_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Date">
            <input type="date" required className={inputClass} value={draft.date} onChange={set("date")} />
          </Field>
          {draft.type !== "SPLIT" && (
            <Field label="Account">
              <input list="ledger-accounts" required className={inputClass} value={draft.account} onChange={set("account")} />
              <datalist id="ledger-accounts">
                {accounts.map((a) => (
                  <option key={a.id} value={a.label} />
                ))}
              </datalist>
            </Field>
          )}
          {draft.type !== "SPLIT" && draft.account.trim() && !known && (
            <>
              <Field label="Broker (new account)">
                <input required className={inputClass} value={draft.broker} onChange={set("broker")} />
              </Field>
              <Field label="Account type (new account)">
                <select className={inputClass} value={draft.account_type} onChange={set("account_type")}>
                  {ACCOUNT_TYPES.map((t) => (
                    <option key={t} value={t}>
                      {accountTypeLabel(t)}
                    </option>
                  ))}
                </select>
              </Field>
            </>
          )}
          {used.ticker && (
            <Field label="Ticker, with its market suffix">
              <input required className={inputClass} placeholder="XYZ.TO" value={draft.ticker} onChange={set("ticker")} />
            </Field>
          )}
          {used.ticker && (
            <Field label="Security type (new security)">
              <select className={inputClass} value={draft.asset_type} onChange={set("asset_type")}>
                {ASSET_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </Field>
          )}
          {used.quantity && (
            <Field label={draft.type === "SPLIT" ? "Ratio (new units per old)" : "Units"}>
              <input required inputMode="decimal" className={inputClass} value={draft.quantity} onChange={set("quantity")} />
            </Field>
          )}
          {used.price && (
            <Field label={draft.type.startsWith("TRANSFER") ? "Cost per unit (if known)" : "Price per unit"}>
              <input
                required={!draft.type.startsWith("TRANSFER")}
                inputMode="decimal"
                className={inputClass}
                value={draft.price}
                onChange={set("price")}
              />
            </Field>
          )}
          {used.amount && (
            <Field label="Amount">
              <input required inputMode="decimal" className={inputClass} value={draft.amount} onChange={set("amount")} />
            </Field>
          )}
          <Field label="Currency">
            <input required maxLength={3} className={inputClass} value={draft.currency} onChange={set("currency")} />
          </Field>
          {draft.type !== "SPLIT" && (
            <Field label="Fees">
              <input inputMode="decimal" className={inputClass} value={draft.fees} onChange={set("fees")} />
            </Field>
          )}
          {draft.currency.trim().toUpperCase() !== "CAD" && (
            <Field label="CAD per unit of currency (blank: Bank of Canada)">
              <input inputMode="decimal" className={inputClass} value={draft.fx_rate} onChange={set("fx_rate")} />
            </Field>
          )}
          <div className="sm:col-span-2">
            <Field label="Notes">
              <input className={inputClass} value={draft.notes} onChange={set("notes")} />
            </Field>
          </div>
          {save.isError && (
            <ul role="alert" className="space-y-1 text-sm text-negative sm:col-span-2">
              {errorsOf(save.error).map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
          )}
        </form>
      )}
    </Modal>
  );
}
