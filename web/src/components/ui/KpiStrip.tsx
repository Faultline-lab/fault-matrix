import React from "react";
import { cn } from "../../lib/cn";

export interface KpiTileProps extends React.HTMLAttributes<HTMLDivElement> {
  label: React.ReactNode;
  value: React.ReactNode;
  subline?: React.ReactNode;
  subLine?: React.ReactNode;
  caption?: React.ReactNode;
  visual?: React.ReactNode;
}

export function KpiTile({
  label,
  value,
  subline,
  subLine,
  caption,
  visual,
  className,
  ...props
}: KpiTileProps) {
  const subtitle = subline ?? subLine ?? caption;

  return (
    <div
      className={cn(
        "flex min-w-0 flex-col border-l border-border-hairline px-3 last:pr-0",
        "max-md:odd:border-l-0 max-md:odd:pl-0",
        "md:max-lg:[&:nth-child(3n+1)]:border-l-0 md:max-lg:[&:nth-child(3n+1)]:pl-0",
        "lg:first:border-l-0 lg:first:pl-0",
        className
      )}
      {...props}
    >
      <span className="truncate text-2xs font-semibold uppercase tracking-wider text-text-muted">
        {label}
      </span>
      <strong className="my-0.5 block text-[15px] sm:text-[20px] xl:text-[22px] font-semibold tracking-tight tabular-nums text-text-primary leading-tight break-words">
        {value}
      </strong>
      {visual && <div className="mt-1 h-[21px] flex items-center">{visual}</div>}
      {subtitle && (
        <span className="mt-1 block text-2xs text-text-muted leading-normal">
          {subtitle}
        </span>
      )}
    </div>
  );
}

export interface KpiStripProps extends React.HTMLAttributes<HTMLDivElement> {
  columns?: number;
  eyebrow?: React.ReactNode;
  context?: React.ReactNode;
  estimate?: React.ReactNode;
}

export function KpiStrip({
  columns = 5,
  eyebrow,
  context,
  estimate,
  children,
  className,
  ...props
}: KpiStripProps) {
  return (
    <div
      className={cn(
        "mb-6 space-y-3.5 rounded-[10px] border border-border-hairline bg-surface p-5 shadow-xs",
        className
      )}
      {...props}
    >
      {(eyebrow || context || estimate) && (
        <div className="flex flex-wrap items-center gap-2 border-b border-border-hairline pb-3 text-sm">
          {eyebrow && (
            <span className="border-r border-border-hairline pr-2 text-2xs font-bold uppercase tracking-wider text-text-muted">
              {eyebrow}
            </span>
          )}
          {context && (
            <span className="font-semibold text-text-primary">{context}</span>
          )}
          {estimate && (
            <span className="ml-auto text-xs text-text-muted">{estimate}</span>
          )}
        </div>
      )}
      <div
        className={cn(
          "grid grid-cols-2 gap-y-4 md:grid-cols-3 lg:grid-cols-5",
          columns === 4 && "lg:grid-cols-4",
          columns === 3 && "lg:grid-cols-3"
        )}
      >
        {children}
      </div>
    </div>
  );
}
