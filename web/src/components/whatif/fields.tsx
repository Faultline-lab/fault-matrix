import React from "react";
import { cn } from "../../lib/cn";
import { Input } from "../ui/input";
import { Select } from "../ui/select";

export interface FieldOption {
  value: string;
  label: string;
  /** The raw API identifier, shown as a tooltip on the option. */
  title?: string;
}

interface FieldCommon {
  id: string;
  label: string;
  hint?: string;
  /** The server's inline message for this control. */
  error?: string;
  className?: string;
}

/** An error is linked alone; otherwise the hint is the description. */
function describedBy(id: string, hint?: string, error?: string): string | undefined {
  if (error) return `${id}-error`;
  if (hint) return `${id}-hint`;
  return undefined;
}

function FieldNote({ id, hint, error }: { id: string; hint?: string; error?: string }) {
  return (
    <>
      {hint && (
        <p id={`${id}-hint`} className="text-2xs text-text-muted">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className="text-2xs font-medium text-status-failed-text">
          {error}
        </p>
      )}
    </>
  );
}

export interface TextFieldProps extends FieldCommon {
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  /** A unit shown inside the right edge of the control. */
  unit?: string;
  /** A symbol shown inside the left edge of the control. */
  prefix?: string;
  /** Label for screen readers only (rows that already have a visible caption). */
  srOnlyLabel?: boolean;
  /** A longer accessible name that still contains the visible label. */
  ariaLabel?: string;
}

/** A labelled number/text control at the one field height (32 px). */
export function TextField({
  id,
  label,
  value,
  onChange,
  hint,
  error,
  disabled,
  unit,
  prefix,
  srOnlyLabel,
  ariaLabel,
  className,
}: TextFieldProps) {
  return (
    <div className={cn("flex min-w-0 flex-col gap-1", className)}>
      <label
        htmlFor={id}
        className={cn(
          "text-xs font-medium text-text-secondary",
          srOnlyLabel && "sr-only"
        )}
      >
        {label}
      </label>
      <div className="relative">
        {prefix && (
          <span
            aria-hidden="true"
            className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-xs text-text-muted"
          >
            {prefix}
          </span>
        )}
        <Input
          id={id}
          type="text"
          inputMode="decimal"
          value={value}
          disabled={disabled}
          aria-label={ariaLabel}
          onChange={(e) => onChange(e.target.value)}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy(id, hint, error)}
          className={cn(
            "h-8 font-mono text-xs tabular-nums",
            prefix && "pl-6",
            unit && "pr-14"
          )}
        />
        {unit && (
          <span
            aria-hidden="true"
            className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-2xs text-text-muted"
          >
            {unit}
          </span>
        )}
      </div>
      <FieldNote id={id} hint={hint} error={error} />
    </div>
  );
}

export interface ChoiceFieldProps extends FieldCommon {
  value: string;
  onValueChange: (value: string) => void;
  options: FieldOption[];
  /** Label for screen readers only (rows that already have a visible caption). */
  srOnlyLabel?: boolean;
  disabled?: boolean;
}

/** A Radix select that carries the same label, hint and invalid contract as TextField. */
export function ChoiceField({
  id,
  label,
  value,
  onValueChange,
  options,
  hint,
  error,
  srOnlyLabel,
  disabled,
  className,
}: ChoiceFieldProps) {
  // A stored demand may name a metric that this results file no longer lists.
  const allOptions =
    value && !options.some((o) => o.value === value)
      ? [{ value, label: value, title: value }, ...options]
      : options;

  return (
    <div className={cn("flex min-w-0 flex-col gap-1", className)}>
      <label
        htmlFor={id}
        className={cn(
          "text-xs font-medium text-text-secondary",
          srOnlyLabel && "sr-only"
        )}
      >
        {label}
      </label>
      <Select
        id={id}
        label={label}
        value={value}
        onValueChange={onValueChange}
        options={allOptions}
        disabled={disabled}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(id, hint, error)}
        className="w-full"
      />
      <FieldNote id={id} hint={hint} error={error} />
    </div>
  );
}
