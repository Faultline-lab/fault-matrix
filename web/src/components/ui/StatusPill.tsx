import React from "react";
import { cn } from "../../lib/cn";

export type PillStatus =
  | "met"
  | "passed"
  | "fails"
  | "failed"
  | "unknown"
  | "warning"
  | "undecided"
  | "info"
  | string;

export interface StatusPillProps extends React.HTMLAttributes<HTMLSpanElement> {
  status: PillStatus;
  dot?: boolean;
}

export function StatusPill({
  status,
  dot = true,
  children,
  className,
  ...props
}: StatusPillProps) {
  const normalized = String(status).toLowerCase().trim();

  let style = "bg-surface-raised text-text-secondary border-border-default";
  if (
    normalized === "met" ||
    normalized === "passed" ||
    normalized === "recommend" ||
    normalized === "recommended" ||
    normalized === "ship"
  ) {
    style = "bg-status-met-bg text-status-met-text border-status-met-border";
  } else if (
    normalized === "fails" ||
    normalized === "failed" ||
    normalized === "none" ||
    normalized === "block"
  ) {
    style = "bg-status-failed-bg text-status-failed-text border-status-failed-border";
  } else if (
    normalized === "unknown" ||
    normalized === "warning" ||
    normalized === "undecided" ||
    normalized === "provisional" ||
    normalized === "review"
  ) {
    style =
      "bg-status-provisional-bg text-status-provisional-text border-status-provisional-border";
  } else if (normalized === "info") {
    style = "bg-status-info-bg text-status-info-text border-status-info-border";
  }

  const displayText = children ?? status;

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-[0.055em] leading-[15px] whitespace-nowrap",
        style,
        className
      )}
      {...props}
    >
      {dot && (
        <span
          className="h-1.5 w-1.5 rounded-full bg-current shrink-0"
          aria-hidden="true"
        />
      )}
      <span>{displayText}</span>
    </span>
  );
}
