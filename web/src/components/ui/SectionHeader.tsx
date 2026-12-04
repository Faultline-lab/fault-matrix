import React from "react";
import { cn } from "../../lib/cn";

export interface SectionHeaderProps
  extends Omit<React.HTMLAttributes<HTMLDivElement>, "title"> {
  eyebrow?: React.ReactNode;
  title: React.ReactNode;
  count?: React.ReactNode;
  actions?: React.ReactNode;
  level?: 1 | 2 | 3;
}

export function SectionHeader({
  eyebrow,
  title,
  count,
  actions,
  level = 2,
  className,
  ...props
}: SectionHeaderProps) {
  const Heading = level === 1 ? "h1" : level === 3 ? "h3" : "h2";

  return (
    <div
      className={cn(
        "flex flex-wrap items-center justify-between gap-3 mb-3",
        className
      )}
      {...props}
    >
      <div>
        {eyebrow && (
          <div className="text-[9px] font-semibold uppercase tracking-[0.115em] text-text-muted mb-1">
            {eyebrow}
          </div>
        )}
        <Heading className="text-xl font-semibold tracking-tight text-text-primary leading-tight">
          {title}
          {count != null && (
            <span className="ml-1.5 inline-block text-xs font-normal text-text-muted align-middle">
              {count}
            </span>
          )}
        </Heading>
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}
