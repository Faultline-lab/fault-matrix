import React, { useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import { useResults } from "../api/queries";
import { useTitle } from "../lib/useTitle";
import { metricLabel } from "../lib/labels";
import { PageHeader } from "../components/ui/page-header";
import { LoadingState } from "../components/ui/skeleton";
import { ErrorState } from "../components/ui/error-state";
import { EmptyState } from "../components/ui/empty-state";
import { KpiStrip, KpiTile } from "../components/ui/KpiStrip";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../components/ui/tabs";
import type { ChartView } from "../components/chart/ChartFrame";
import {
  ALL_EFFECT_SERIES_VISIBLE,
  EffectLegend,
  EffectPanels,
  EffectTables,
  type EffectSeriesId,
  type EffectVisibility,
} from "../components/charts/effects/MainEffects";
import { SearchEstimate } from "../components/honesty/SearchEstimate";
import {
  buildEffectFactors,
  effectDomain,
  metricUnit,
} from "../lib/tradeoff";
import { chartColors } from "../lib/tokens";
import { useColorScheme } from "../lib/colorScheme";

export function EffectsView() {
  useTitle("Factor effects");

  const scheme = useColorScheme();
  const colors = useMemo(() => chartColors(scheme), [scheme]);

  const [searchParams, setSearchParams] = useSearchParams();
  const isTableView = searchParams.get("view") === "table";

  const [visible, setVisible] = useState<EffectVisibility>(
    ALL_EFFECT_SERIES_VISIBLE
  );

  const { data: results, isLoading, error, refetch } = useResults();

  const factorEffects = results?.factor_effects;

  const metricInfo = useMemo(() => {
    if (!factorEffects?.metric || !results?.metrics) return null;
    return results.metrics.find((m) => m.name === factorEffects.metric) ?? null;
  }, [factorEffects?.metric, results?.metrics]);

  const factors = useMemo(
    () => (factorEffects ? buildEffectFactors(factorEffects.factors) : []),
    [factorEffects]
  );
  const domain = useMemo(() => effectDomain(factors), [factors]);

  const handleViewChange = (view: ChartView) =>
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (view === "table") next.set("view", "table");
      else next.delete("view");
      return next;
    });

  if (isLoading || error || !results) {
    return (
      <section className="space-y-4">
        <PageHeader eyebrow="Analysis & exploration" title="Factor effects" />
        {error ? (
          <ErrorState error={error} onRetry={() => void refetch()} />
        ) : (
          <LoadingState label="Loading factor effects..." rows={8} />
        )}
      </section>
    );
  }

  if (!factorEffects) {
    return (
      <section data-ready className="space-y-4">
        <PageHeader eyebrow="Analysis & exploration" title="Factor effects" />
        <EmptyState title="Factor effects are not available for this result." />
      </section>
    );
  }

  // The one-line description keeps the Chart|Table switch on the title row, as
  // on Trade-offs; the longer method sentence moves to the summary below it.
  const basis =
    factors.length > 0
      ? "Each option's mean over the configurations measured in the first race round, one vote " +
        "per configuration; configurations dropped for failing a must are left out."
      : "";
  const description = metricInfo
    ? `Main effects on ${metricLabel(metricInfo.name)}${
        metricUnit(metricInfo) ? ` (${metricUnit(metricInfo)})` : ""
      }.`
    : `Main effects on the factor metric.`;

  const unit = metricInfo ? metricUnit(metricInfo) : undefined;
  const leftOutMax = factorEffects.left_out?.length ?? 0;

  const strip = (
    <KpiStrip
      columns={3}
      eyebrow="Factor effects"
      context={
        metricInfo
          ? `${metricLabel(metricInfo.name)}${unit ? ` (${unit})` : ""}`
          : "Factor metric"
      }
      estimate={<SearchEstimate detail="from the first race round only" />}
    >
      <KpiTile
        label="Factors"
        value={factors.length}
        caption="counted from the API's factor list"
      />
      <KpiTile
        label="Options"
        value={factors.reduce((sum, factor) => sum + factor.options.length, 0)}
        caption="counted from the API's option means"
      />
      <KpiTile
        label="Left out for musts"
        value={leftOutMax}
        caption={
          leftOutMax === 0
            ? "counted from the API's left-out list (none dropped)"
            : "counted from the API's left-out list"
        }
      />
    </KpiStrip>
  );

  const toggleSeries = (id: EffectSeriesId) =>
    setVisible((current) => ({ ...current, [id]: !current[id] }));

  return (
    <section data-ready>
      <Tabs
        value={isTableView ? "table" : "chart"}
        onValueChange={(next) => handleViewChange(next as ChartView)}
        className="space-y-3"
      >
        <PageHeader
          eyebrow="Analysis & exploration"
          title="Factor effects"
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

        {strip}
        <p className="text-sm text-text-secondary">
          <span className="inline-flex flex-wrap items-center gap-2">
            {basis && <span className="text-xs text-text-muted">{basis}</span>}
            <span className="text-xs text-text-muted">{factorEffects.note}</span>
            {factorEffects.left_out_note && (
              <span className="text-xs text-text-muted">
                {factorEffects.left_out_note}
              </span>
            )}
          </span>
        </p>
        {!isTableView && <EffectLegend visible={visible} onToggle={toggleSeries} />}

        {factors.length === 0 ? (
          <div role="status">
            <EmptyState title="Factor effects are not available for this result." />
          </div>
        ) : (
          <>
            <TabsContent value="chart">
              <EffectPanels
                factors={factors}
                domain={domain}
                metricInfo={metricInfo}
                scheme={scheme}
                colors={colors}
                visible={visible}
              />
            </TabsContent>
            <TabsContent value="table">
              <EffectTables factors={factors} metricInfo={metricInfo} />
            </TabsContent>
          </>
        )}
      </Tabs>
    </section>
  );
}

export default EffectsView;
