import React from "react";

import { Badge } from "@/components/ui/Badge";
import { type Account, formatAccountDate, formatAccountTimestamp, STALE_AFTER_DAYS } from "@/utils/accounts";
import { cn } from "@/utils/cn";

interface BalanceDateProps {
  account: Pick<Account, "balance_as_of" | "freshness" | "updated_at">;
  className?: string;
}

/**
 * "As of Nov 30", with a Stale badge past 45 days. Without a balance date it
 * says when Canopy last updated the balance instead, never "as of".
 */
export function BalanceDate({ account, className }: BalanceDateProps) {
  if (account.balance_as_of) {
    return (
      <span className={cn("inline-flex flex-wrap items-center gap-1.5", className)}>
        <span>As of {formatAccountDate(account.balance_as_of)}</span>
        {account.freshness === "stale" && (
          <Badge variant="warning" size="sm">
            Stale<span className="sr-only">: this balance is more than {STALE_AFTER_DAYS} days old</span>
          </Badge>
        )}
      </span>
    );
  }
  if (account.updated_at) {
    return <span className={className}>Updated {formatAccountTimestamp(account.updated_at)}</span>;
  }
  return <span className={className}>Balance date unknown</span>;
}
