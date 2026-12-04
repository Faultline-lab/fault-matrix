import React from "react";
import { cn } from "../../../lib/cn";

export interface IntervalSwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  className?: string;
}

/** The "Show all intervals" switch; its state lives in the URL. */
export function IntervalSwitch({
  checked,
  onChange,
  className,
}: IntervalSwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      onClick={() => onChange(!checked)}
      className={cn(
        "inline-flex min-h-[44px] items-center gap-2 text-xs font-medium text-text-secondary transition-colors duration-150 hover:text-text-primary md:min-h-7",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring",
        className
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          "relative inline-flex h-4 w-7 items-center rounded-full border transition-colors duration-150",
          checked
            ? "border-accent-solid bg-accent-solid"
            : "border-border-default bg-surface-raised"
        )}
      >
        <span
          className={cn(
            "inline-block h-2.5 w-2.5 rounded-full bg-surface transition-transform duration-150",
            checked ? "translate-x-3.5" : "translate-x-0.5"
          )}
        />
      </span>
      Show all intervals
    </button>
  );
}
