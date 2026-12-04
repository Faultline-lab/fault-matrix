import React from "react";
import {
  AlertTriangle,
  CheckCircle2,
  HelpCircle,
  Info,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import { cn } from "../../lib/cn";

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  variant?:
    | "default"
    | "secondary"
    | "outline"
    | "success"
    | "destructive"
    | "warning"
    | "info";
}

export function Badge({
  className,
  variant = "default",
  ...props
}: BadgeProps) {
  const variantStyles = {
    default: "bg-text-primary text-surface",
    secondary: "bg-surface-raised text-text-primary border border-border-hairline",
    outline: "border border-border-default text-text-secondary",
    success:
      "bg-status-met-bg text-status-met-text border border-status-met-border",
    destructive:
      "bg-status-failed-bg text-status-failed-text border border-status-failed-border",
    warning:
      "bg-status-provisional-bg text-status-provisional-text border border-status-provisional-border",
    info: "bg-status-info-bg text-status-info-text border border-status-info-border",
  };

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-2xs font-semibold tracking-wide",
        variantStyles[variant],
        className
      )}
      {...props}
    />
  );
}

export type StatusKind =
  | "met"
  | "failed"
  | "unknown"
  | "provisional"
  | "info"
  | "warning"
  | "recommended"
  | "incumbent";

const STATUS: Record<
  StatusKind,
  { label: string; Icon: typeof Info; style: string }
> = {
  met: {
    label: "met",
    Icon: CheckCircle2,
    style: "bg-status-met-bg text-status-met-text border-status-met-border",
  },
  failed: {
    label: "failed",
    Icon: XCircle,
    style: "bg-status-failed-bg text-status-failed-text border-status-failed-border",
  },
  unknown: {
    label: "unknown",
    Icon: HelpCircle,
    style: "bg-status-unknown-bg text-status-unknown-text border-status-unknown-border",
  },
  provisional: {
    label: "provisional",
    Icon: AlertTriangle,
    style:
      "bg-status-provisional-bg text-status-provisional-text border-status-provisional-border",
  },
  info: {
    label: "info",
    Icon: Info,
    style: "bg-status-info-bg text-status-info-text border-status-info-border",
  },
  warning: {
    label: "warning",
    Icon: ShieldAlert,
    style: "bg-status-warning-bg text-status-warning-text border-status-warning-border",
  },
  recommended: {
    label: "recommended",
    Icon: CheckCircle2,
    style:
      "bg-identity-recommended-bg text-identity-recommended-text border-identity-recommended-border",
  },
  incumbent: {
    label: "incumbent",
    Icon: Info,
    style:
      "bg-identity-incumbent-bg text-identity-incumbent-text border-identity-incumbent-border",
  },
};

export interface StatusBadgeProps extends Omit<React.HTMLAttributes<HTMLSpanElement>, "children"> {
  kind: StatusKind;
  /** Overrides the default visible word. */
  label?: React.ReactNode;
  /** Omit the icon option is not offered: status is icon + text + colour. */
  showIcon?: boolean;
}

export function StatusBadge({
  kind,
  label,
  showIcon = true,
  className,
  ...props
}: StatusBadgeProps) {
  const config = STATUS[kind];
  const Icon = config.Icon;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-2xs font-semibold",
        config.style,
        className
      )}
      {...props}
    >
      {showIcon && <Icon aria-hidden="true" className="h-3 w-3 shrink-0" />}
      <span>{label ?? config.label}</span>
    </span>
  );
}
