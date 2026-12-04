import React from "react";
import { cn } from "../../lib/cn";

/** The one h2 scale used by every view's section headings (BUGS A11). */
export const SECTION_HEADING_CLASS =
  "text-xl font-semibold tracking-tight text-text-primary";

/** The h3 scale for a block inside a section. */
export const SECTION_SUBHEADING_CLASS =
  "text-sm font-semibold tracking-tight text-text-primary";

/** The h4 scale for a labelled list inside a section block. */
export const SECTION_MINOR_HEADING_CLASS =
  "text-2xs font-semibold uppercase tracking-wider text-text-muted";

export interface PanelProps
  extends Omit<React.HTMLAttributes<HTMLDivElement>, "title"> {
  title?: React.ReactNode;
  actions?: React.ReactNode;
}

/** Self-contained module: 1px hairline boundary, surface fill, compact padding, 10px radius. */
export function Panel({ title, actions, children, className, ...props }: PanelProps) {
  return (
    <div
      className={cn("rounded-lg border border-border-hairline bg-surface p-4 shadow-xs", className)}
      {...props}
    >
      {(title || actions) && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          {title && (
            <h3 className="text-sm font-semibold text-text-primary">{title}</h3>
          )}
          {actions}
        </div>
      )}
      {children}
    </div>
  );
}

export interface SectionProps
  extends Omit<React.HTMLAttributes<HTMLElement>, "title"> {
  title: React.ReactNode;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  level?: 2 | 3;
}

/** A titled region anchored to a rule, not a nested card. */
export function Section({
  title,
  description,
  actions,
  level = 2,
  children,
  className,
  ...props
}: SectionProps) {
  const id = React.useId();
  const Heading = level === 2 ? "h2" : "h3";
  return (
    <section aria-labelledby={id} className={cn("space-y-3", className)} {...props}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <Heading
            id={id}
            className={cn(SECTION_HEADING_CLASS, level === 3 && SECTION_SUBHEADING_CLASS)}
          >
            {title}
          </Heading>
          {description && (
            <p className="mt-0.5 text-xs text-text-muted">{description}</p>
          )}
        </div>
        {actions}
      </div>
      {children}
    </section>
  );
}
