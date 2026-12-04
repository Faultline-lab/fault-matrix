import React from "react";
import { Badge } from "../ui/badge";
import { SEARCH_ESTIMATE } from "../../lib/format";
import { cn } from "../../lib/cn";

export interface SearchEstimateProps {
  detail?: string | null;
  className?: string;
}

/**
 * Enforces Product Rule b:
 * Anything computed from the race carries exactly the text: search estimate (optimistic)
 * Optional `detail` prop appended after a colon (for example ": from the first race round only").
 */
export function SearchEstimate({ detail, className }: SearchEstimateProps) {
  let label = SEARCH_ESTIMATE;

  if (detail) {
    const cleanDetail = detail.trim().replace(/^:\s*/, "");
    if (cleanDetail) {
      label = `${SEARCH_ESTIMATE}: ${cleanDetail}`;
    }
  }

  return (
    <Badge
      variant="outline"
      className={cn("font-normal normal-case tracking-normal text-2xs", className)}
    >
      {label}
    </Badge>
  );
}
