import React from "react";
import { cn } from "../../lib/cn";

export interface PageHeaderProps {
  title: string;
  /** Optional UI v3 eyebrow: 10px uppercase accent text with a 17px rule. */
  eyebrow?: React.ReactNode;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  /** The results timestamp, already formatted. */
  timestamp?: React.ReactNode;
  className?: string;
}

/** The one page frame: eyebrow, h1, description, actions and the results timestamp. */
export function PageHeader({
  title,
  eyebrow,
  description,
  actions,
  timestamp,
  className,
}: PageHeaderProps) {
  return (
    <header
      data-page-header=""
      className={cn(
        "flex flex-wrap items-start justify-between gap-3 pb-1",
        className
      )}
    >
      <div className="min-w-0">
        {eyebrow && (
          <div className="mb-1.5 flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.12em] text-accent">
            <span className="inline-block h-0.5 w-[17px] bg-accent" aria-hidden="true" />
            <span>{eyebrow}</span>
          </div>
        )}
        <h1 className="text-[34px] font-semibold leading-[1.12] tracking-[-1.75px] text-text-primary xl:text-[38px]">
          {title}
        </h1>
        {description && (
          <p className="mt-1 text-sm text-text-muted">{description}</p>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        {timestamp && (
          <span className="text-xs text-text-muted">Results from {timestamp}</span>
        )}
        {actions}
      </div>
    </header>
  );
}
