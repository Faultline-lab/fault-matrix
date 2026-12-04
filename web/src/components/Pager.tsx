import React from "react";
import { formatCount } from "../lib/format";
import { Button } from "./ui/button";

export interface PagerProps {
  total: number;
  offset: number;
  limit: number;
  onOffsetChange: (newOffset: number) => void;
  label?: string;
  className?: string;
}

export function Pager({
  total,
  offset,
  limit,
  onOffsetChange,
  label = "Pagination",
  className,
}: PagerProps) {
  const hasRows = total > 0 && limit > 0;
  const lastPageOffset = hasRows ? Math.floor((total - 1) / limit) * limit : 0;
  const safeOffset = hasRows ? Math.min(Math.max(0, offset), lastPageOffset) : 0;
  const start = safeOffset + 1;
  const end = Math.min(safeOffset + limit, total);

  const prevDisabled = !hasRows || safeOffset <= 0;
  const nextDisabled = !hasRows || safeOffset + limit >= total;

  const handlePrevious = () => {
    if (!prevDisabled) {
      onOffsetChange(Math.max(0, safeOffset - limit));
    }
  };

  const handleNext = () => {
    if (!nextDisabled) {
      onOffsetChange(safeOffset + limit);
    }
  };

  return (
    <nav
      aria-label={label}
      className={className ?? "flex items-center justify-between gap-4 py-3"}
    >
      <div className="text-sm text-text-secondary ">
        {hasRows
          ? `Rows ${formatCount(start)} to ${formatCount(end)} of ${formatCount(total)}`
          : "No rows"}
      </div>
      <div className="flex items-center gap-2">
        <Button
          variant="outline"
          size="sm"
          onClick={handlePrevious}
          disabled={prevDisabled}
        >
          Previous
        </Button>
        <Button
          variant="outline"
          size="sm"
          onClick={handleNext}
          disabled={nextDisabled}
        >
          Next
        </Button>
      </div>
    </nav>
  );
}
