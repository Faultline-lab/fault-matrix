import React from "react";
import { cn } from "../../lib/cn";

/** Sticky, dense table shell. Consumers place their own thead/tbody inside. */
export function DataTable({
  className,
  children,
  ...props
}: React.TableHTMLAttributes<HTMLTableElement>) {
  return (
    <div className="w-full overflow-x-auto">
      <table
        className={cn("w-full border-collapse text-left text-sm", className)}
        {...props}
      >
        {children}
      </table>
    </div>
  );
}

export const TABLE_HEADER_CLASS = "sticky top-0 z-10 bg-surface-raised";
export const TABLE_HEAD_CELL_CLASS =
  "h-8 border-b border-border-default px-3 text-2xs font-semibold uppercase tracking-wider text-text-muted";
export const TABLE_ROW_CLASS =
  "h-9 border-b border-border-hairline transition-colors duration-150 hover:bg-accent-subtle";
export const TABLE_CELL_CLASS = "px-3 py-1.5";
export const TABLE_NUMERIC_CLASS =
  "px-3 py-1.5 text-right font-mono tabular-nums";
