import React, { useRef, useState } from "react";
import { FileUp } from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/Button";
import { ApiError, apiRequest, describeApiError } from "@/lib/api";
import type { ImportReport } from "@/utils/investments";

function upload(path: string, file: File): Promise<ImportReport> {
  const form = new FormData();
  form.append("file", file);
  return apiRequest<ImportReport>(path, { method: "POST", body: form }).catch((error: unknown) => {
    // A refused commit returns the same report with 422: show it rather than a bare error.
    if (error instanceof ApiError && error.status === 422 && error.detail && typeof error.detail === "object" && "rows" in error.detail) {
      return error.detail as ImportReport;
    }
    throw error;
  });
}

function Summary({ report }: { report: ImportReport }) {
  const problems = report.rows.filter((r) => r.errors.length > 0 || r.warnings.length > 0);
  return (
    <div className="space-y-3 text-sm">
      <p className="text-ink">
        {report.committed ? "Imported" : "Preview"}: <strong>{report.rows_new}</strong> new,{" "}
        {report.rows_duplicate} already in the ledger, <span className={report.rows_error ? "text-negative" : ""}>{report.rows_error} with errors</span>
        {" "}of {report.rows_total} rows.
      </p>
      {(report.accounts_to_create.length > 0 || report.assets_to_create.length > 0) && !report.committed && (
        <p className="text-ink-muted">
          {report.accounts_to_create.length > 0 && <>New accounts: {report.accounts_to_create.join(", ")}. </>}
          {report.assets_to_create.length > 0 && <>New securities: {report.assets_to_create.join(", ")}.</>}
        </p>
      )}
      {[...report.file_errors, ...report.file_warnings].map((m) => (
        <p key={m} className={report.file_errors.includes(m) ? "text-negative" : "text-ink-muted"}>
          {m}
        </p>
      ))}
      {problems.length > 0 && (
        <ul className="max-h-64 space-y-1 overflow-y-auto rounded-md border border-line p-2">
          {problems.map((row) => (
            <li key={row.line}>
              <span className="num text-ink-subtle">Line {row.line}</span>{" "}
              {row.errors.map((e) => (
                <span key={e} className="text-negative">
                  {e}{" "}
                </span>
              ))}
              {row.warnings.map((w) => (
                <span key={w} className="text-ink-muted">
                  {w}{" "}
                </span>
              ))}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * The canonical trade CSV (docs/TRADE_LEDGER.md): preview first, then commit.
 * A file with any error is refused whole, and re-importing adds nothing new.
 */
export function LedgerImport() {
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);

  const preview = useMutation({
    mutationFn: (f: File) => upload("/v1/ledger/import/preview", f),
    onSuccess: setReport,
  });
  const commit = useMutation({
    mutationFn: (f: File) => upload("/v1/ledger/import/commit", f),
    onSuccess: (r) => {
      setReport(r);
      if (r.committed) queryClient.invalidateQueries({ queryKey: ["investments"] });
    },
  });
  const error = preview.error ?? commit.error;
  const canCommit = Boolean(file && report && !report.committed && report.rows_error === 0 && report.rows_new > 0);

  return (
    <section aria-labelledby="ledger-import" className="rounded-lg border border-line bg-surface p-4">
      <h2 id="ledger-import" className="text-base font-semibold text-ink">
        Import trades (CSV)
      </h2>
      <p className="mt-1 text-sm text-ink-muted">
        One row per buy, sell, dividend, transfer or split, from any broker. The format is in the trade ledger guide;
        importing the same file twice adds nothing.
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <input
          ref={inputRef}
          type="file"
          accept=".csv,text/csv"
          aria-label="Trade CSV file"
          className="sr-only"
          onChange={(e) => {
            const f = e.target.files?.[0] ?? null;
            setFile(f);
            setReport(null);
            preview.reset();
            commit.reset();
            if (f) preview.mutate(f);
          }}
        />
        <Button variant="secondary" leftIcon={<FileUp className="h-4 w-4" />} onClick={() => inputRef.current?.click()} loading={preview.isPending}>
          {file ? "Choose another file" : "Choose CSV"}
        </Button>
        {file && <span className="text-sm text-ink-muted">{file.name}</span>}
        {canCommit && file && (
          <Button variant="primary" onClick={() => commit.mutate(file)} loading={commit.isPending}>
            Import {report?.rows_new} rows
          </Button>
        )}
      </div>
      {error && (
        <p role="alert" className="mt-3 text-sm text-negative">
          {describeApiError(error)}
        </p>
      )}
      {report && (
        <div className="mt-4" aria-live="polite">
          <Summary report={report} />
        </div>
      )}
    </section>
  );
}
