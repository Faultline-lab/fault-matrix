import React from "react";
import { AlertOctagon } from "lucide-react";
import { ApiError } from "../../api/client";
import { Button } from "./button";
import { cn } from "../../lib/cn";

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError && error.message) return error.message;
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === "string" && error.trim().length > 0) return error;
  return "The server did not answer.";
}

export interface ErrorStateProps {
  error?: unknown;
  /** Refetches the failed query. Without it the Retry button is not rendered. */
  onRetry?: () => void | Promise<unknown>;
  className?: string;
}

export function ErrorState({ error, onRetry, className }: ErrorStateProps) {
  const [retrying, setRetrying] = React.useState(false);

  const retry = async () => {
    if (!onRetry) return;
    setRetrying(true);
    try {
      await onRetry();
    } finally {
      setRetrying(false);
    }
  };

  return (
    <div
      role="alert"
      aria-live="assertive"
      className={cn(
        "mx-auto my-8 max-w-lg rounded-md border border-status-failed-border p-4 text-center",
        className
      )}
    >
      <AlertOctagon
        aria-hidden="true"
        className="mx-auto mb-2 h-6 w-6 text-status-failed-text"
      />
      <p className="text-sm font-semibold text-text-primary">
        Failed to load dashboard data
      </p>
      <pre className="my-3 overflow-x-auto rounded-sm border border-border-hairline bg-surface p-3 text-left text-2xs font-mono text-status-failed-text">
        {errorMessage(error)}
      </pre>
      {onRetry && (
        <Button variant="secondary" size="sm" loading={retrying} onClick={retry}>
          {retrying ? "Retrying…" : "Retry"}
        </Button>
      )}
    </div>
  );
}
