import React from "react";
import { LoadingState } from "./skeleton";
import { ErrorState } from "./error-state";

export interface QueryBoundaryProps {
  /** True while the query has no data yet. */
  pending: boolean;
  error?: unknown;
  onRetry?: () => void | Promise<unknown>;
  /** A view-shaped skeleton; defaults to the generic one. */
  skeleton?: React.ReactNode;
  children: React.ReactNode;
}

/**
 * The shared query boundary: loading skeleton, error with Retry, otherwise the
 * view's content. Empty states belong to the view (it knows what is missing).
 */
export function QueryBoundary({
  pending,
  error,
  onRetry,
  skeleton,
  children,
}: QueryBoundaryProps) {
  if (error) {
    return <ErrorState error={error} onRetry={onRetry} />;
  }
  if (pending) {
    return <>{skeleton ?? <LoadingState />}</>;
  }
  return <>{children}</>;
}
