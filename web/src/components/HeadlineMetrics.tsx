import React from "react";
import type { components } from "../api/schema";
import { formatCount, formatMetric, formatRate } from "../lib/format";
import { metricLabel } from "../lib/labels";
import { useColorScheme } from "../lib/colorScheme";
import { DESIGN_TOKENS } from "../lib/tokens";
import { EChart } from "./chart/EChart";
import { KpiStrip, KpiTile } from "./ui/KpiStrip";

type Headline = components["schemas"]["Headline"];
type MetricInfo = components["schemas"]["MetricInfo"];

export interface HeadlineMetricsProps {
  headline: Headline;
  metricInfo: MetricInfo[];
}

function RateMicroBar({ value, label }: { value: number; label: string }) {
  const scheme = useColorScheme();
  const tokens = DESIGN_TOKENS[scheme];
  const count = 20;
  const clamped = Math.max(0, Math.min(1, value));
  const fractions = Array.from({ length: count }, (_, i) =>
    Math.max(0, Math.min(1, clamped * count - i))
  );

  const option = {
    animation: false,
    grid: { left: 0, right: 0, top: 4, bottom: 4 },
    xAxis: { type: "value", show: false, min: 0, max: count },
    yAxis: { type: "value", show: false, min: 0, max: 1 },
    series: [
      {
        type: "custom",
        silent: true,
        data: fractions.map((v, i) => [i, v]),
        renderItem: (params: any, api: any) => {
          const i = api.value(0);
          const f = api.value(1);
          const c = params.coordSys;
          const step = c.width / count;
          const w = Math.max(1.5, step - 2);
          const h = 8;
          const x = c.x + i * step;
          const y = c.y + (c.height - h) / 2;
          return {
            type: "group",
            children: [
              {
                type: "rect",
                shape: { x, y, width: w, height: h, r: 1.3 },
                style: { fill: tokens.grid },
              },
              ...(f > 0
                ? [
                    {
                      type: "rect",
                      shape: { x, y, width: w * f, height: h, r: 1.3 },
                      style: { fill: tokens.goodLine },
                    },
                  ]
                : []),
            ],
          };
        },
      },
    ],
  };

  return <EChart option={option} ariaLabel={label} height={21} />;
}

/**
 * The held-out headline as a prototype KPI strip with ECharts microvisuals for
 * rate metrics (A3 display labels, raw API name as the tooltip). The headline
 * schema carries point estimates only, so no interval is shown.
 */
export function HeadlineMetrics({ headline, metricInfo }: HeadlineMetricsProps) {
  const infoMap = new Map(metricInfo.map((m) => [m.name, m]));
  const entries = Object.entries(headline.metrics);
  const cols = Math.min(5, Math.max(3, entries.length));

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3 text-xs text-text-muted">
        <span className="font-semibold text-text-primary">{headline.label}</span>
        <span aria-hidden="true">·</span>
        <span>{formatCount(headline.scenarios)} scenarios</span>
        <span aria-hidden="true">·</span>
        <span>{formatCount(headline.runs)} runs</span>
      </div>
      {entries.length > 0 && (
        <KpiStrip columns={cols} className="mb-0">
          {entries.map(([name, value]) => {
            const info = infoMap.get(name);
            const isRate = info?.kind === "rate" && typeof value === "number";
            return (
              <KpiTile
                key={name}
                label={
                  <span title={name} className="block truncate">
                    {metricLabel(name)}
                  </span>
                }
                value={formatMetric(value, info)}
                visual={
                  isRate ? (
                    <RateMicroBar
                      value={value}
                      label={`${metricLabel(name)} ${formatRate(value)}`}
                    />
                  ) : undefined
                }
                caption={info?.unit ? `Unit: ${info.unit}` : undefined}
              />
            );
          })}
        </KpiStrip>
      )}
    </div>
  );
}
