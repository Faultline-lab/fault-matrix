import React, { useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useResults } from "../api/queries";
import { useTradeoff, type TradeoffItem } from "../api/tradeoffQueries";
import { TRADEOFF_DEFAULTS } from "../api/defaults";
import { useTitle } from "../lib/useTitle";
import { metricLabel } from "../lib/labels";
import { formatMetric } from "../lib/format";
import { PageHeader } from "../components/ui/page-header";
import { LoadingState } from "../components/ui/skeleton";
import { ErrorState } from "../components/ui/error-state";
import { EmptyState } from "../components/ui/empty-state";
import { Select } from "../components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../components/ui/tabs";
import { EChart } from "../components/chart/EChart";
import type { ChartView } from "../components/chart/ChartFrame";
import { KpiStrip, KpiTile } from "../components/ui/KpiStrip";
import { SectionHeader } from "../components/ui/SectionHeader";
import { TradeoffLegend } from "../components/charts/tradeoffs/TradeoffLegend";
import { TradeoffTable } from "../components/charts/tradeoffs/TradeoffTable";
import { HighlightedPoints } from "../components/charts/tradeoffs/HighlightedPoints";
import { IntervalSwitch } from "../components/charts/tradeoffs/IntervalSwitch";
import { Stack, stackText } from "../components/Stack";
import { SearchEstimate } from "../components/honesty/SearchEstimate";
import {
  ALL_TRADEOFF_SERIES_VISIBLE,
  axisTitle,
  buildIntervalOverlay,
  buildTradeoffChartOption,
  buildTradeoffSummaryParts,
  highlightedPoints,
  metricUnit,
  partitionPlottedItems,
  type TradeoffSeriesId,
  type TradeoffVisibility,
} from "../lib/tradeoff";
import { chartColors } from "../lib/tokens";
import { useColorScheme } from "../lib/colorScheme";

const TABLE_LIMIT = 25;

export function TradeoffsView() {
  useTitle("Trade-offs");

  const scheme = useColorScheme();
  const colors = useMemo(() => chartColors(scheme), [scheme]);

  const [searchParams, setSearchParams] = useSearchParams();
  const xParam = searchParams.get("x") || undefined;
  const yParam = searchParams.get("y") || undefined;
  const isTableView = searchParams.get("view") === "table";
  const showAllIntervals = searchParams.get("intervals") === "all";
  const rawOffset = Number.parseInt(searchParams.get("offset") ?? "0", 10);
  const offset = Number.isFinite(rawOffset) && rawOffset > 0 ? rawOffset : 0;

  const [visible, setVisible] = useState<TradeoffVisibility>(
    ALL_TRADEOFF_SERIES_VISIBLE
  );
  const [highlightedId, setHighlightedId] = useState<string | null>(null);
  // The chart's globalout (a tooltip moving out from under the pointer) must not
  // wipe a point the keyboard selected in the chips list.
  const keyboardHighlight = useRef(false);
  const setHighlightFromChip = (id: string | null) => {
    keyboardHighlight.current = id !== null;
    setHighlightedId(id);
  };
  const setHighlightFromPointer = (id: string | null) => {
    if (id === null && keyboardHighlight.current) return;
    keyboardHighlight.current = false;
    setHighlightedId(id);
  };

  const {
    data: results,
    isLoading: isResultsLoading,
    error: resultsError,
    refetch: refetchResults,
  } = useResults();

  const {
    data: tradeoffData,
    isLoading: isTradeoffLoading,
    error: tradeoffError,
    refetch: refetchTradeoff,
  } = useTradeoff(xParam, yParam);

  // With no ?x / ?y the request omits both; the contract's default axes only name/format them here.
  const xName = xParam ?? TRADEOFF_DEFAULTS.x;
  const yName = yParam ?? TRADEOFF_DEFAULTS.y;

  const xMetricInfo = useMemo(
    () => results?.metrics?.find((m) => m.name === xName) ?? null,
    [results?.metrics, xName]
  );
  const yMetricInfo = useMemo(
    () => results?.metrics?.find((m) => m.name === yName) ?? null,
    [results?.metrics, yName]
  );

  const metricOptions = useMemo(
    () =>
      (results?.metrics ?? []).map((metric) => {
        const unit = metricUnit(metric);
        return {
          value: metric.name,
          label: unit
            ? `${metricLabel(metric.name)} (${unit})`
            : metricLabel(metric.name),
        };
      }),
    [results?.metrics]
  );

  const factorList = useMemo(
    () => Object.keys(results?.factors ?? {}),
    [results?.factors]
  );
  const items = tradeoffData?.items ?? [];
  const { plotted, notPlotted } = useMemo(
    () => partitionPlottedItems(items),
    [items]
  );

  // The table is a slice of the API's array, in the API's order.
  const tableItems = items.slice(offset, offset + TABLE_LIMIT);

  const chartOption = useMemo(() => {
    if (!tradeoffData?.items) return null;
    return buildTradeoffChartOption({
      items: tradeoffData.items,
      xMetricInfo,
      yMetricInfo,
      factors: results?.factors,
      colors,
      visible,
      showAllIntervals,
    });
  }, [tradeoffData?.items, xMetricInfo, yMetricInfo, results?.factors, colors, visible, showAllIntervals]);

  const highlightCandidates = useMemo(() => highlightedPoints(items), [items]);

  const highlightOverlay = useMemo(() => {
    const xAxis = chartOption?.xAxis as { min?: number; max?: number } | undefined;
    const yAxis = chartOption?.yAxis as { min?: number; max?: number } | undefined;
    const xDomain: [number, number] | null =
      typeof xAxis?.min === "number" && typeof xAxis?.max === "number"
        ? [xAxis.min, xAxis.max]
        : null;
    const yDomain: [number, number] | null =
      typeof yAxis?.min === "number" && typeof yAxis?.max === "number"
        ? [yAxis.min, yAxis.max]
        : null;
    return buildIntervalOverlay(
      highlightedId
        ? items.find((item) => item.config_id === highlightedId)
        : null,
      colors,
      { xDomain, yDomain, xMetricInfo, yMetricInfo }
    );
  }, [highlightedId, items, colors, chartOption, xMetricInfo, yMetricInfo]);

  const summaryParts = useMemo(
    () => buildTradeoffSummaryParts(items, xMetricInfo, yMetricInfo, factorList),
    [items, xMetricInfo, yMetricInfo, factorList]
  );

  const updateParams = (mutate: (next: URLSearchParams) => void) =>
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      mutate(next);
      return next;
    });

  const handleXChange = (value: string) =>
    updateParams((next) => next.set("x", value));
  const handleYChange = (value: string) =>
    updateParams((next) => next.set("y", value));

  const handleViewChange = (view: ChartView) =>
    updateParams((next) => {
      if (view === "table") {
        next.set("view", "table");
      } else {
        next.delete("view");
        next.delete("offset");
      }
    });

  const handleOffsetChange = (nextOffset: number) =>
    updateParams((next) => {
      if (nextOffset > 0) next.set("offset", String(nextOffset));
      else next.delete("offset");
    });

  const handleIntervalsChange = (checked: boolean) =>
    updateParams((next) => {
      if (checked) next.set("intervals", "all");
      else next.delete("intervals");
    });

  const toggleSeries = (id: TradeoffSeriesId) =>
    setVisible((current) => ({ ...current, [id]: !current[id] }));

  const error = resultsError ?? tradeoffError;
  const loading = !error && (isResultsLoading || isTradeoffLoading || !results || !tradeoffData);

  if (loading || error || !results || !tradeoffData) {
    return (
      <section className="space-y-4">
        <PageHeader eyebrow="Analysis & exploration" title="Trade-offs" />
        {error ? (
          <ErrorState
            error={error}
            onRetry={() => {
              void refetchResults();
              void refetchTradeoff();
            }}
          />
        ) : (
          <LoadingState label="Loading trade-offs..." rows={8} />
        )}
      </section>
    );
  }

  const description = tradeoffData.total > 0
    ? `${axisTitle(xName, xMetricInfo)} against ${axisTitle(
        yName,
        yMetricInfo
      )}, ${tradeoffData.total} configurations.`
    : undefined;

  const recommended = items.find((item) => item.is_recommended) ?? null;
  const incumbent = items.find((item) => item.is_incumbent) ?? null;
  const paretoCount = items.filter((item) => item.pareto).length;
  const coords = (item: TradeoffItem | null) => {
    if (!item) return "not in this space";
    const stackFactors =
      factorList.length > 0 ? factorList : Object.keys(item.options ?? {});
    const stack = stackText(item.options, stackFactors);
    return (
      <span title={item.config_id}>
        {metricLabel(xName)} · {stack}
        <span className="sr-only"> ({item.config_id})</span>
      </span>
    );
  };

  const strip = (
    <KpiStrip
      columns={4}
      eyebrow="At a glance"
      context={metricLabel(yName) + " against " + metricLabel(xName)}
    >
      <KpiTile
        label="Configurations"
        value={tradeoffData.total}
        caption={`${plotted.length} with both axes measured`}
      />
      <KpiTile
        label="Pareto front"
        value={paretoCount}
        caption="counted from the API's Pareto flags"
      />
      <KpiTile
        label="Recommended"
        value={formatMetric(recommended?.x?.value, xMetricInfo)}
        caption={coords(recommended)}
        title={recommended?.config_id}
      />
      <KpiTile
        label="Incumbent"
        value={formatMetric(incumbent?.x?.value, xMetricInfo)}
        caption={coords(incumbent)}
        title={incumbent?.config_id}
      />
    </KpiStrip>
  );

  const controls = (
    <div className="space-y-4">
      {strip}
      <div className="flex flex-wrap items-end gap-x-4 gap-y-3">
        <div className="space-y-1" title={xName}>
          <label
            htmlFor="x-axis-select"
            className="block text-2xs font-semibold uppercase tracking-wider text-text-muted"
          >
            X axis
          </label>
          <Select
            id="x-axis-select"
            label="X axis"
            value={xName}
            onValueChange={handleXChange}
            options={metricOptions}
          />
        </div>
        <div className="space-y-1" title={yName}>
          <label
            htmlFor="y-axis-select"
            className="block text-2xs font-semibold uppercase tracking-wider text-text-muted"
          >
            Y axis
          </label>
          <Select
            id="y-axis-select"
            label="Y axis"
            value={yName}
            onValueChange={handleYChange}
            options={metricOptions}
          />
        </div>
        <div className="flex items-center gap-3">
          <SearchEstimate />
          {/* The switch only draws chart intervals; the table always prints them. */}
          {!isTableView && (
            <IntervalSwitch
              checked={showAllIntervals}
              onChange={handleIntervalsChange}
            />
          )}
        </div>
      </div>
    </div>
  );

  const points = (
    <HighlightedPoints
      items={highlightCandidates}
      highlightedId={highlightedId}
      onHighlight={setHighlightFromChip}
      factors={factorList}
      xName={xName}
      yName={yName}
      xInfo={xMetricInfo}
      yInfo={yMetricInfo}
    />
  );

  const plot =
    plotted.length === 0 ? (
      <EmptyState title="No measured configurations available for trade-off evaluation." />
    ) : (
      chartOption && (
        <EChart
          option={chartOption}
          overlaySeries={highlightOverlay}
          focusConfigId={highlightedId}
          onPointHover={setHighlightFromPointer}
          ariaLabel={`Trade-offs: ${metricLabel(yName)} against ${metricLabel(xName)}`}
          height="clamp(220px, 38vw, 440px)"
        />
      )
    );

  const chart = (
    <div className="rounded-[10px] border border-border-hairline bg-surface px-4 pb-4 pt-3 shadow-xs">
      <SectionHeader eyebrow="Observed trade-off" title="Trade-off map" />
      {plot}

      {points}

      {notPlotted.length > 0 && (
        <div className="mt-4 border-t border-border-hairline pt-3">
          <h2 className="mb-1 text-sm font-semibold tracking-tight text-text-primary">
            Not plotted
          </h2>
          <ul className="list-disc space-y-1 pl-5 text-xs text-text-secondary">
            {notPlotted.map((item) => {
              const unknownAxis =
                item.x?.value === null && item.y?.value === null
                  ? `${metricLabel(xName)} is unknown, ${metricLabel(yName)} is unknown`
                  : item.x?.value === null
                  ? `${metricLabel(xName)} is unknown`
                  : `${metricLabel(yName)} is unknown`;
              return (
                <li key={item.config_id}>
                  <Link
                    to={`/config/${encodeURIComponent(item.config_id)}`}
                    className="font-mono text-accent hover:underline"
                  >
                    {item.config_id}
                  </Link>
                  {" ("}
                  <Stack options={item.options} factors={factorList} />
                  {") — "}
                  <span>{unknownAxis}</span>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );

  const table = (
    <div className="overflow-hidden rounded-[10px] border border-border-hairline bg-surface shadow-xs">
      <div className="px-4 pt-3">
        <SectionHeader
          eyebrow="Every configuration"
          title="All configurations"
          count={tradeoffData.total}
          actions={
            <span className="font-mono text-2xs tabular-nums text-text-muted">
              {axisTitle(xName, xMetricInfo)} / {axisTitle(yName, yMetricInfo)}
            </span>
          }
        />
      </div>
      <TradeoffTable
        items={tableItems}
        total={tradeoffData.total}
        xName={xName}
        yName={yName}
        xInfo={xMetricInfo}
        yInfo={yMetricInfo}
        factors={factorList}
        offset={offset}
        limit={TABLE_LIMIT}
        onOffsetChange={handleOffsetChange}
      />
    </div>
  );

  return (
    <section data-ready>
      <Tabs
        value={isTableView ? "table" : "chart"}
        onValueChange={(next) => handleViewChange(next as ChartView)}
        className="space-y-3"
      >
        <PageHeader
          eyebrow="Analysis & exploration"
          title="Trade-offs"
          description={description}
          actions={
            <TabsList
              variant="segmented"
              aria-label="Toggle visual chart or tabular data"
              className="md:mt-[21px]"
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
        {summaryParts.length > 0 && (
          <p className="text-sm tabular-nums text-text-secondary">
            {summaryParts.map((part, index) => (
              <React.Fragment key={`${part.role}-${part.configId}`}>
                {index > 0 && " "}
                <span title={part.configId}>
                  {part.role} {part.label}
                  {part.hasStack && (
                    <span className="sr-only"> ({part.configId})</span>
                  )}
                  {`: ${part.metrics}`}
                </span>
              </React.Fragment>
            ))}
          </p>
        )}
        {!isTableView && (
          <TradeoffLegend visible={visible} onToggle={toggleSeries} />
        )}

        {items.length === 0 ? (
          <div role="status">
            <EmptyState title="No measured configurations available for trade-off evaluation." />
          </div>
        ) : (
          <>
            <TabsContent value="chart">{chart}</TabsContent>
            <TabsContent value="table">{table}</TabsContent>
          </>
        )}
      </Tabs>
    </section>
  );
}

export default TradeoffsView;
