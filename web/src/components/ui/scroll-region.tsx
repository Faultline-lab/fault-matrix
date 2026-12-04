import React from "react";
import { cn } from "../../lib/cn";

export interface ScrollRegionProps {
  /** Accessible name of the scrollable region. */
  label: string;
  children: React.ReactNode;
  className?: string;
}

/**
 * A keyboard-focusable horizontal scroll region (CTO F5). An edge fade is
 * shown only on a side that still hides content, decided from the scroll
 * position and the element's own geometry, never from the data. Scroll events
 * are coalesced to one geometry read per frame, and the state only changes when
 * the answer does, so scrolling never re-renders the region's content.
 */
export function ScrollRegion({ label, children, className }: ScrollRegionProps) {
  const ref = React.useRef<HTMLDivElement>(null);
  const frame = React.useRef<number | null>(null);
  const [edges, setEdges] = React.useState({ left: false, right: false });
  // The rendered answer, so a scroll that cannot change it costs no commit.
  const shown = React.useRef({ left: false, right: false });

  const measure = React.useCallback(() => {
    frame.current = null;
    const el = ref.current;
    if (!el) return;
    const left = el.scrollLeft > 1;
    const right = el.scrollWidth - el.clientWidth - el.scrollLeft > 1;
    if (left === shown.current.left && right === shown.current.right) return;
    shown.current = { left, right };
    setEdges(shown.current);
  }, []);

  const schedule = React.useCallback(() => {
    if (frame.current !== null) return;
    frame.current =
      typeof requestAnimationFrame === "function"
        ? requestAnimationFrame(measure)
        : (setTimeout(measure, 0) as unknown as number);
  }, [measure]);

  React.useEffect(() => {
    measure();
    const el = ref.current;
    if (!el) return;
    const observer =
      typeof ResizeObserver !== "undefined" ? new ResizeObserver(schedule) : null;
    observer?.observe(el);
    // The first child is the scrolling content; observing it catches a wider
    // table without re-subscribing on every render of `children`.
    if (el.firstElementChild) observer?.observe(el.firstElementChild);
    window.addEventListener("resize", schedule);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", schedule);
      if (frame.current !== null) {
        if (typeof cancelAnimationFrame === "function") cancelAnimationFrame(frame.current);
        else clearTimeout(frame.current);
        frame.current = null;
      }
    };
  }, [measure, schedule, children]);

  return (
    <div className={cn("relative", className)}>
      <div
        ref={ref}
        role="region"
        aria-label={label}
        tabIndex={0}
        onScroll={schedule}
        className="overflow-x-auto focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
      >
        {children}
      </div>
      {edges.left && (
        <div
          data-scroll-fade="left"
          aria-hidden="true"
          className="pointer-events-none absolute inset-y-0 left-0 w-8 bg-gradient-to-r from-surface to-transparent"
        />
      )}
      {edges.right && (
        <div
          data-scroll-fade="right"
          aria-hidden="true"
          className="pointer-events-none absolute inset-y-0 right-0 w-8 bg-gradient-to-l from-surface to-transparent"
        />
      )}
    </div>
  );
}
