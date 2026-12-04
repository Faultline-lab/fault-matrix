import React from "react";
import { PageHeader } from "../ui/page-header";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../ui/tabs";

export type ChartView = "chart" | "table";

export interface ChartFrameProps {
  title: string;
  description?: React.ReactNode;
  /** The API's own values in a short visible sentence. */
  summary?: React.ReactNode;
  /** Static legend or an interactive legend control. */
  legend?: React.ReactNode;
  /** Extra controls beside the chart/table switch, such as the axis selects. */
  controls?: React.ReactNode;
  view: ChartView;
  onViewChange: (view: ChartView) => void;
  chart: React.ReactNode;
  table: React.ReactNode;
  empty?: boolean;
  emptyState?: React.ReactNode;
}

/**
 * The one chart frame: page title, unit in the description, the interactive
 * legend, the API-value summary and the Radix chart/table switch with its
 * two labelled panels.
 */
export function ChartFrame({
  title,
  description,
  summary,
  legend,
  controls,
  view,
  onViewChange,
  chart,
  table,
  empty = false,
  emptyState,
}: ChartFrameProps) {
  return (
    <Tabs
      value={view}
      onValueChange={(next) => onViewChange(next as ChartView)}
      className="space-y-3"
    >
      <PageHeader
        title={title}
        description={description}
        actions={
          <TabsList
            variant="segmented"
            aria-label="Toggle visual chart or tabular data"
          >
            <TabsTrigger variant="segmented" value="chart">
              Chart
            </TabsTrigger>
            <TabsTrigger variant="segmented" value="table">
              Table
            </TabsTrigger>
          </TabsList>
        }
      />

      {controls}
      {summary && (
        <p className="text-sm text-text-secondary">{summary}</p>
      )}
      {legend}

      {empty ? (
        <div role="status">{emptyState}</div>
      ) : (
        <>
          <TabsContent value="chart">{chart}</TabsContent>
          <TabsContent value="table">{table}</TabsContent>
        </>
      )}
    </Tabs>
  );
}
