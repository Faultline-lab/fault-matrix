import React from "react";
import { cn } from "../../lib/cn";

export interface SkeletonProps extends React.HTMLAttributes<HTMLDivElement> {
  /** Number of stacked blocks. */
  rows?: number;
}

/** A layout-reserving placeholder; the pulse stops under reduced motion. */
export function Skeleton({ className, rows = 1, ...props }: SkeletonProps) {
  return (
    <div className={cn("space-y-2", className)} aria-hidden="true" {...props}>
      {Array.from({ length: rows }).map((_, index) => (
        <div
          key={index}
          className="h-4 w-full animate-pulse rounded-sm bg-surface-raised"
        />
      ))}
    </div>
  );
}

export interface LoadingStateProps {
  /** Screen-reader text; also keeps the visible "Loading" contract of the views. */
  label?: string;
  rows?: number;
  className?: string;
}

/** Skeleton that reserves the view layout and announces that data is loading. */
export function LoadingState({ label = "Loading", rows = 6, className }: LoadingStateProps) {
  return (
    <div
      aria-busy="true"
      className={cn("space-y-3", className)}
    >
      <span className="sr-only">{label}</span>
      <Skeleton rows={rows} />
    </div>
  );
}
