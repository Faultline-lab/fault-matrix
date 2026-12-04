import React from "react";
import { CheckCircle2, HelpCircle, XCircle } from "lucide-react";
import { Tooltip } from "../ui/tooltip";
import { cn } from "../../lib/cn";

export interface MustStatusProps {
  status: "met" | "failed" | "unknown" | string | null | undefined;
  note?: string | null;
  className?: string;
}

/**
 * Enforces Product Rule d:
 * Must status is text + icon + colour: "met", "failed", "unknown".
 * Unknown is never green. The icon is aria-hidden; the text is real text.
 * Optional `note` is shown in a tooltip.
 */
export function MustStatus({ status, note, className }: MustStatusProps) {
  let normalizedStatus: "met" | "failed" | "unknown" = "unknown";
  if (status === "met") normalizedStatus = "met";
  else if (status === "failed") normalizedStatus = "failed";

  const config = {
    met: {
      text: "met",
      Icon: CheckCircle2,
      style:
        "bg-status-met-bg text-status-met-text border-status-met-border",
    },
    failed: {
      text: "failed",
      Icon: XCircle,
      style:
        "bg-status-failed-bg text-status-failed-text border-status-failed-border",
    },
    unknown: {
      text: "unknown",
      Icon: HelpCircle,
      style:
        "bg-status-unknown-bg text-status-unknown-text border-status-unknown-border",
    },
  }[normalizedStatus];

  const IconComponent = config.Icon;

  const badge = (
    <span
      tabIndex={note ? 0 : undefined}
      className={cn(
        "inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-2xs font-semibold",
        config.style,
        note && "cursor-help underline decoration-dotted underline-offset-2 rounded-xs",
        className
      )}
    >
      <IconComponent aria-hidden="true" className="w-3 h-3 shrink-0" />
      <span>{config.text}</span>
    </span>
  );

  if (note) {
    return <Tooltip content={note}>{badge}</Tooltip>;
  }

  return badge;
}
