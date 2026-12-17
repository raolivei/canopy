import { cn } from "@/utils/cn";
import { PERIOD_CONFIGS, PeriodConfig, TimePeriod } from "@/utils/dateFiltering";

interface PeriodSelectorProps {
  selectedPeriod: TimePeriod;
  onPeriodChange: (period: TimePeriod) => void;
  periods?: PeriodConfig[];
  className?: string;
}

/**
 * Period selector button group for filtering time-series data.
 * Provides quick access to common time periods (5D, 1M, 3M, etc.)
 */
export function PeriodSelector({
  selectedPeriod,
  onPeriodChange,
  periods = PERIOD_CONFIGS,
  className,
}: PeriodSelectorProps) {
  return (
    <div
      className={cn(
        "flex w-fit gap-0.5 overflow-x-auto rounded-lg bg-muted p-0.5",
        className
      )}
      role="group"
      aria-label="Time period selector"
    >
      {periods.map((period) => (
        <button
          type="button"
          key={period.value}
          onClick={() => onPeriodChange(period.value)}
          className={cn(
            "whitespace-nowrap rounded-md px-2.5 py-1 text-xs font-medium transition-colors sm:px-3 sm:text-sm",
            selectedPeriod === period.value
              ? "bg-surface text-ink shadow-xs"
              : "text-ink-muted hover:text-ink"
          )}
          aria-pressed={selectedPeriod === period.value}
        >
          {period.label}
        </button>
      ))}
    </div>
  );
}
