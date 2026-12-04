import React from "react";
import { Tabs as RadixTabs } from "radix-ui";
import { cn } from "../../lib/cn";

export const Tabs = RadixTabs.Root;
export const TabsContent = React.forwardRef<
  React.ComponentRef<typeof RadixTabs.Content>,
  React.ComponentPropsWithoutRef<typeof RadixTabs.Content>
>(({ className, ...props }, ref) => (
  <RadixTabs.Content
    ref={ref}
    className={cn(
      "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring rounded-xs",
      className
    )}
    {...props}
  />
));
TabsContent.displayName = "TabsContent";

export interface TabsListProps
  extends React.ComponentPropsWithoutRef<typeof RadixTabs.List> {
  /** "segmented" is the small chart/table switch; "underline" is the page tabs. */
  variant?: "segmented" | "underline";
}

export const TabsList = React.forwardRef<
  React.ComponentRef<typeof RadixTabs.List>,
  TabsListProps
>(({ className, variant = "underline", ...props }, ref) => (
  <RadixTabs.List
    ref={ref}
    className={cn(
      variant === "segmented"
        ? "inline-flex items-center gap-0.5 rounded-sm border border-border-hairline bg-surface-raised p-0.5"
        : "flex items-center gap-1 border-b border-border-hairline",
      className
    )}
    {...props}
  />
));
TabsList.displayName = "TabsList";

export interface TabsTriggerProps
  extends React.ComponentPropsWithoutRef<typeof RadixTabs.Trigger> {
  variant?: "segmented" | "underline";
}

export const TabsTrigger = React.forwardRef<
  React.ComponentRef<typeof RadixTabs.Trigger>,
  TabsTriggerProps
>(({ className, variant = "underline", ...props }, ref) => (
  <RadixTabs.Trigger
    ref={ref}
    className={cn(
      "inline-flex items-center justify-center font-medium transition-colors duration-150",
      "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring focus-visible:ring-offset-1 focus-visible:ring-offset-canvas rounded-xs",
      "disabled:pointer-events-none disabled:opacity-40",
      variant === "segmented"
        ? "h-7 rounded-xs px-2.5 py-1 text-xs text-text-muted hover:text-text-secondary data-[state=active]:bg-surface data-[state=active]:font-semibold data-[state=active]:text-text-primary data-[state=active]:shadow-sm"
        : "h-9 border-b-2 border-transparent px-4 py-2 text-sm text-text-muted hover:text-text-primary data-[state=active]:border-accent data-[state=active]:font-semibold data-[state=active]:text-accent -mb-px",
      className
    )}
    {...props}
  />
));
TabsTrigger.displayName = "TabsTrigger";
