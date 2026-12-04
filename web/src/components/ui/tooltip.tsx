import React from "react";
import { Tooltip as RadixTooltip } from "radix-ui";
import { cn } from "../../lib/cn";

export interface TooltipProps {
  content: React.ReactNode;
  children: React.ReactNode;
  side?: "top" | "right" | "bottom" | "left";
  sideOffset?: number;
  className?: string;
  delayDuration?: number;
}

/**
 * Accessible tooltip built on Radix UI: hover or keyboard focus shows the
 * content, Escape dismisses it, focus is never stolen.
 */
export function Tooltip({
  content,
  children,
  side = "top",
  sideOffset = 4,
  className,
  delayDuration = 200,
}: TooltipProps) {
  if (!content) {
    return <>{children}</>;
  }

  return (
    <RadixTooltip.Provider delayDuration={delayDuration}>
      <RadixTooltip.Root>
        <RadixTooltip.Trigger asChild>{children}</RadixTooltip.Trigger>
        <RadixTooltip.Portal>
          <RadixTooltip.Content
            side={side}
            sideOffset={sideOffset}
            className={cn(
              "z-dropdown max-w-[280px] rounded-xs border border-border-strong bg-surface-overlay px-2.5 py-1 text-xs text-text-primary shadow-dropdown",
              className
            )}
          >
            {content}
            <RadixTooltip.Arrow className="fill-surface-overlay" />
          </RadixTooltip.Content>
        </RadixTooltip.Portal>
      </RadixTooltip.Root>
    </RadixTooltip.Provider>
  );
}

export const TooltipProvider = RadixTooltip.Provider;
export const TooltipRoot = RadixTooltip.Root;
export const TooltipTrigger = RadixTooltip.Trigger;
export const TooltipContent = RadixTooltip.Content;
export const TooltipPortal = RadixTooltip.Portal;
export const TooltipArrow = RadixTooltip.Arrow;
