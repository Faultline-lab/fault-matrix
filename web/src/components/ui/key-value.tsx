import React from "react";
import { cn } from "../../lib/cn";

export interface KeyValueItem {
  label: React.ReactNode;
  value: React.ReactNode;
}

export interface KeyValueProps {
  items: KeyValueItem[];
  columns?: 1 | 2;
  className?: string;
}

/** A compact definition list: label muted, value primary. */
export function KeyValue({ items, columns = 1, className }: KeyValueProps) {
  return (
    <dl
      className={cn(
        "grid gap-x-6 gap-y-2 text-sm",
        columns === 2 ? "sm:grid-cols-2" : "grid-cols-1",
        className
      )}
    >
      {items.map((item, index) => (
        <div key={index} className="flex flex-wrap items-baseline justify-between gap-2">
          <dt className="text-text-muted">{item.label}</dt>
          <dd className="min-w-0 text-text-primary">{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}
