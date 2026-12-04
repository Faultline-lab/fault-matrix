import React from "react";
import { cn } from "../../lib/cn";

export interface FieldProps {
  label: React.ReactNode;
  htmlFor: string;
  hint?: React.ReactNode;
  className?: string;
  children: React.ReactNode;
}

export function Field({ label, htmlFor, hint, className, children }: FieldProps) {
  const hintId = hint ? `${htmlFor}-hint` : undefined;
  return (
    <div className={cn("min-w-0 space-y-1", className)}>
      <label
        htmlFor={htmlFor}
        className="block text-xs font-semibold text-text-secondary"
      >
        {label}
      </label>
      {children}
      {hint && (
        <p id={hintId} className="text-2xs text-text-muted">
          {hint}
        </p>
      )}
    </div>
  );
}

export interface TextAreaProps
  extends React.TextareaHTMLAttributes<HTMLTextAreaElement> {}

export function TextArea({ className, ...props }: TextAreaProps) {
  return (
    <textarea
      className={cn(
        "block min-h-[80px] w-full rounded-sm border border-border-default bg-surface px-2.5 py-2 text-sm text-text-primary shadow-sm transition-colors",
        "placeholder:text-text-muted",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring",
        "disabled:cursor-not-allowed disabled:opacity-50",
        "aria-[invalid=true]:border-status-failed-border",
        className
      )}
      {...props}
    />
  );
}
