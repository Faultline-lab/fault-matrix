import React from "react";
import { Shield } from "lucide-react";
import { cn } from "../../lib/cn";
import { StatusPill } from "./StatusPill";

export interface DecisionBannerProps
  extends Omit<React.HTMLAttributes<HTMLElement>, "title"> {
  outcome: string;
  title: React.ReactNode;
  description: React.ReactNode;
  eyebrow?: React.ReactNode;
  icon?: React.ReactNode;
}

export function DecisionBanner({
  outcome,
  title,
  description,
  eyebrow = "Release decision",
  icon,
  className,
  ...props
}: DecisionBannerProps) {
  const normalized = outcome.toLowerCase().trim();
  const isWarning = [
    "unknown",
    "undecided",
    "provisional",
    "warning",
    "review",
  ].includes(normalized);
  const isMet = [
    "met",
    "passed",
    "recommend",
    "recommended",
    "ship",
  ].includes(normalized);

  const containerStyle = isWarning
    ? "bg-status-provisional-bg border-status-provisional-border text-text-primary"
    : isMet
    ? "bg-status-met-bg border-status-met-border text-text-primary"
    : "bg-status-failed-bg border-status-failed-border text-text-primary";

  const iconStyle = isWarning
    ? "border-status-provisional-border text-status-provisional-text"
    : isMet
    ? "border-status-met-border text-status-met-text"
    : "border-status-failed-border text-status-failed-text";

  const eyebrowColor = isWarning
    ? "text-status-provisional-text"
    : isMet
    ? "text-status-met-text"
    : "text-status-failed-text";

  return (
    <section
      className={cn(
        "relative isolate flex items-center gap-4 rounded-[10px] border px-5 py-4 overflow-hidden",
        containerStyle,
        className
      )}
      {...props}
    >
      <div
        className={cn(
          "flex h-11 w-10 shrink-0 items-center justify-center rounded-[9px] border bg-surface shadow-xs",
          iconStyle
        )}
      >
        {icon ?? <Shield className="h-6 w-6 stroke-[1.7]" aria-hidden="true" />}
      </div>
      <div className="z-10 min-w-0 flex-1">
        <div className="flex items-center gap-2 mb-1">
          <span
            className={cn(
              "text-[10px] font-bold uppercase tracking-[0.085em]",
              eyebrowColor
            )}
          >
            {eyebrow}
          </span>
          <StatusPill status={outcome} />
        </div>
        <h2 className="text-[22px] font-semibold tracking-tight text-text-primary leading-snug my-0.5">
          {title}
        </h2>
        <p className="text-sm text-text-muted mt-0.5">{description}</p>
      </div>
    </section>
  );
}
