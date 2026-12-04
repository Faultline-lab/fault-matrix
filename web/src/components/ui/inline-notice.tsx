import React from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Info,
  ShieldAlert,
  X,
} from "lucide-react";
import { cn } from "../../lib/cn";

export type NoticeKind = "info" | "success" | "warning" | "error";

const NOTICE: Record<
  NoticeKind,
  { Icon: typeof Info; role: "status" | "alert"; style: string }
> = {
  info: {
    Icon: Info,
    role: "status",
    style: "bg-status-info-bg text-status-info-text border-status-info-border",
  },
  success: {
    Icon: CheckCircle2,
    role: "status",
    style: "bg-status-met-bg text-status-met-text border-status-met-border",
  },
  warning: {
    Icon: AlertTriangle,
    role: "status",
    style:
      "bg-status-provisional-bg text-status-provisional-text border-status-provisional-border",
  },
  error: {
    Icon: ShieldAlert,
    role: "alert",
    style: "bg-status-warning-bg text-status-warning-text border-status-warning-border",
  },
};

export interface InlineNoticeProps {
  kind?: NoticeKind;
  title?: React.ReactNode;
  children?: React.ReactNode;
  onDismiss?: () => void;
  className?: string;
}

/** Inline status alert, or one region of the toast stack. */
export function InlineNotice({
  kind = "info",
  title,
  children,
  onDismiss,
  className,
}: InlineNoticeProps) {
  const config = NOTICE[kind];
  const Icon = config.Icon;
  return (
    <div
      role={config.role}
      aria-live={config.role === "alert" ? "assertive" : "polite"}
      className={cn(
        "flex items-start gap-2 rounded-sm border px-3 py-2 text-xs font-medium",
        config.style,
        className
      )}
    >
      <Icon aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
      <div className="min-w-0 flex-1">
        {title && <p className="font-semibold">{title}</p>}
        {children}
      </div>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss notice"
          className="rounded-xs p-0.5 hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
        >
          <X aria-hidden="true" className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}

export interface ToastRegionProps {
  children?: React.ReactNode;
  className?: string;
}

/** Fixed top-right stack for transient notices. */
export function ToastRegion({ children, className }: ToastRegionProps) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        "pointer-events-none fixed right-4 top-4 z-toast flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2",
        className
      )}
    >
      {children}
    </div>
  );
}
