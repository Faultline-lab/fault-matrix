import React from "react";
import { Select as RadixSelect } from "radix-ui";
import { Check, ChevronDown } from "lucide-react";
import { cn } from "../../lib/cn";

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
  /** Optional tooltip, e.g. the raw API identifier behind a display label. */
  title?: string;
}

export interface SelectProps {
  /** The current value; Radix Select does not accept an empty string for "unset". */
  value: string;
  onValueChange: (value: string) => void;
  options: SelectOption[];
  id?: string;
  label?: string;
  placeholder?: string;
  disabled?: boolean;
  className?: string;
  "aria-invalid"?: boolean | "true" | "false";
  "aria-describedby"?: string;
}

/**
 * Radix UI select: height 32px, token surface, custom dropdown with a check on
 * the active item. Arrow keys, Home/End, Enter/Space and Escape are Radix's.
 */
export function Select({
  value,
  onValueChange,
  options,
  id,
  label,
  placeholder = "Select…",
  disabled,
  className,
  "aria-invalid": ariaInvalid,
  "aria-describedby": ariaDescribedBy,
}: SelectProps) {
  return (
    <RadixSelect.Root value={value} onValueChange={onValueChange} disabled={disabled}>
      <RadixSelect.Trigger
        id={id}
        aria-label={label}
        aria-invalid={ariaInvalid}
        aria-describedby={ariaDescribedBy}
        className={cn(
          "inline-flex h-8 items-center justify-between gap-2 rounded-sm border border-border-default bg-surface px-2.5 text-xs text-text-primary",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring",
          "disabled:cursor-not-allowed disabled:opacity-40 data-[placeholder]:text-text-muted",
          "aria-[invalid=true]:border-status-failed-border aria-[invalid=true]:ring-1 aria-[invalid=true]:ring-status-failed-border",
          className
        )}
      >
        <RadixSelect.Value placeholder={placeholder} />
        <RadixSelect.Icon>
          <ChevronDown aria-hidden="true" className="h-3.5 w-3.5 text-text-muted" />
        </RadixSelect.Icon>
      </RadixSelect.Trigger>
      <RadixSelect.Portal>
        <RadixSelect.Content
          position="popper"
          sideOffset={4}
          className="z-dropdown max-h-72 min-w-[8rem] overflow-hidden rounded-sm border border-border-default bg-surface p-1 text-xs text-text-secondary shadow-dropdown"
        >
          <RadixSelect.Viewport>
            {options.map((option) => (
              <RadixSelect.Item
                key={option.value}
                value={option.value}
                disabled={option.disabled}
                title={option.title}
                className="relative flex h-7 cursor-pointer select-none items-center rounded-xs py-1 pl-6 pr-2 outline-none data-[highlighted]:bg-accent-subtle data-[highlighted]:font-medium data-[highlighted]:text-text-primary data-[disabled]:pointer-events-none data-[disabled]:opacity-40"
              >
                <RadixSelect.ItemIndicator className="absolute left-1.5 inline-flex items-center">
                  <Check aria-hidden="true" className="h-3.5 w-3.5 text-accent" />
                </RadixSelect.ItemIndicator>
                <RadixSelect.ItemText>{option.label}</RadixSelect.ItemText>
              </RadixSelect.Item>
            ))}
          </RadixSelect.Viewport>
        </RadixSelect.Content>
      </RadixSelect.Portal>
    </RadixSelect.Root>
  );
}
