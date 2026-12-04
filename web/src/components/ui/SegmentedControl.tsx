import React from "react";
import { cn } from "../../lib/cn";

export interface SegmentedControlOption<T extends string = string> {
  value: T;
  label: React.ReactNode;
  ariaLabel?: string;
  disabled?: boolean;
}

export interface SegmentedControlProps<T extends string = string>
  extends Omit<React.HTMLAttributes<HTMLDivElement>, "onChange"> {
  options: SegmentedControlOption<T>[];
  value: T;
  onChange: (value: T) => void;
  label?: string;
  size?: "sm" | "md";
}

export function SegmentedControl<T extends string = string>({
  options,
  value,
  onChange,
  label,
  size = "md",
  className,
  ...props
}: SegmentedControlProps<T>) {
  return (
    <div
      role="group"
      aria-label={label}
      className={cn(
        "inline-flex items-center rounded-md border border-border-hairline bg-surface-raised p-0.5 gap-0.5",
        className
      )}
      {...props}
    >
      {options.map((opt) => {
        const isSelected = opt.value === value;
        return (
          <button
            key={opt.value}
            type="button"
            aria-pressed={isSelected}
            aria-label={opt.ariaLabel}
            disabled={opt.disabled}
            onClick={() => onChange(opt.value)}
            className={cn(
              "inline-flex items-center justify-center rounded-sm font-medium transition-all duration-150 border border-transparent select-none cursor-pointer",
              size === "sm" ? "px-2 py-0.5 text-2xs" : "px-2.5 py-1 text-xs",
              isSelected
                ? "bg-surface text-text-primary border-border-hairline shadow-xs font-semibold"
                : "text-text-muted hover:text-text-primary hover:bg-surface/50",
              opt.disabled && "cursor-not-allowed opacity-50"
            )}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}
