import React from "react";
import { Loader2 } from "lucide-react";
import { cn } from "../../lib/cn";

export type ButtonVariant =
  | "default"
  | "primary"
  | "secondary"
  | "outline"
  | "ghost"
  | "destructive"
  | "danger";

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: "sm" | "md" | "lg" | "icon";
  loading?: boolean;
}

export function Button({
  className,
  variant = "default",
  size = "md",
  loading = false,
  type = "button",
  children,
  disabled,
  ...props
}: ButtonProps) {
  const baseStyles =
    "inline-flex items-center justify-center font-medium rounded-md transition-all duration-150 " +
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring focus-visible:ring-offset-2 focus-visible:ring-offset-canvas " +
    "disabled:pointer-events-none disabled:opacity-50 select-none cursor-pointer active:translate-y-px shadow-xs";

  const variantStyles: Record<ButtonVariant, string> = {
    default:
      "bg-surface text-text-primary border border-border-hairline hover:bg-surface-raised",
    primary:
      "bg-accent-solid text-on-accent hover:bg-accent-solid-hover border border-transparent",
    secondary:
      "bg-surface-raised text-text-primary border border-border-hairline hover:bg-surface",
    outline:
      "border border-border-default bg-transparent text-text-primary hover:bg-surface-raised",
    ghost:
      "bg-transparent text-text-secondary hover:bg-surface-raised hover:text-text-primary shadow-none",
    destructive:
      "bg-status-failed-bg text-status-failed-text border border-status-failed-border hover:opacity-90",
    danger:
      "bg-status-failed-bg text-status-failed-text border border-status-failed-border hover:opacity-90",
  };

  const sizeStyles = {
    sm: "h-[31px] px-2.5 text-xs gap-1.5",
    md: "h-9 px-3.5 text-sm gap-2",
    lg: "h-11 px-5 text-base gap-2.5",
    icon: "h-8 w-8 p-0",
  };

  return (
    <button
      type={type}
      aria-busy={loading || undefined}
      disabled={disabled || loading}
      className={cn(baseStyles, variantStyles[variant], sizeStyles[size], className)}
      {...props}
    >
      {loading && <Loader2 aria-hidden="true" className="h-3.5 w-3.5 animate-spin" />}
      {children}
    </button>
  );
}
