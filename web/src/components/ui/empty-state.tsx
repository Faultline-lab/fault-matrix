import React from "react";
import { Inbox, type LucideIcon } from "lucide-react";
import { cn } from "../../lib/cn";

export interface EmptyStateProps {
  icon?: LucideIcon;
  title: React.ReactNode;
  description?: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
}

export function EmptyState({
  icon: Icon = Inbox,
  title,
  description,
  action,
  className,
}: EmptyStateProps) {
  return (
    <section className={cn("mx-auto max-w-md px-6 py-12 text-center", className)}>
      <Icon aria-hidden="true" className="mx-auto h-8 w-8 text-text-muted" />
      <h2 className="mt-3 text-sm font-semibold text-text-primary">{title}</h2>
      {description && <p className="mt-1 text-xs text-text-muted">{description}</p>}
      {action && <div className="mt-4 flex justify-center">{action}</div>}
    </section>
  );
}
