import React from "react";
import { Tooltip } from "../ui/tooltip";
import { cn } from "../../lib/cn";
import { UNKNOWN } from "../../lib/format";

export interface UnknownValueProps {
  reason?: string | null;
  className?: string;
}

/**
 * Enforces Product Rule c:
 * null or undefined is shown as the word "unknown" (with a tooltip giving the reason
 * when one is passed), never 0, "-", blank or "$0.00".
 */
export function UnknownValue({ reason, className }: UnknownValueProps) {
  const content = (
    <span
      tabIndex={reason ? 0 : undefined}
      aria-description={reason || undefined}
      className={cn(
        "italic text-text-muted select-none",
        reason &&
          "cursor-help underline decoration-dotted underline-offset-2 rounded-xs",
        className
      )}
    >
      {UNKNOWN}
    </span>
  );

  if (reason) {
    return <Tooltip content={reason}>{content}</Tooltip>;
  }

  return content;
}
