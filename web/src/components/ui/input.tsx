import React from "react";
import { cn } from "../../lib/cn";

export interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {}

export function Input({ className, type = "text", ...props }: InputProps) {
  return (
    <input
      type={type}
      className={cn(
        "flex h-8 w-full rounded-sm border border-border-default bg-surface px-2.5 py-1 text-sm text-text-primary shadow-sm transition-colors",
        "placeholder:text-text-muted",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring",
        "disabled:cursor-not-allowed disabled:opacity-50",
        "aria-[invalid=true]:border-status-failed-border aria-[invalid=true]:ring-1 aria-[invalid=true]:ring-status-failed-border",
        className
      )}
      {...props}
    />
  );
}
