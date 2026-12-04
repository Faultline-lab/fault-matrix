import React, { lazy, Suspense } from "react";
import { createBrowserRouter, type RouteObject } from "react-router";
import { Shell } from "./Shell";
import { RecommendationView } from "../views/RecommendationView";
import { LeaderboardView } from "../views/LeaderboardView";
import { SearchLogView } from "../views/SearchLogView";
import { ConfigDetailView } from "../views/ConfigDetailView";
import { WhatIfView } from "../views/WhatIfView";
import { ReleaseAssuranceView } from "../views/ReleaseAssuranceView";
import { ReliabilityView } from "../views/ReliabilityView";
import { SweetSpotView } from "../views/SweetSpotView";
import { EvidenceView } from "../views/EvidenceView";
import { SetupView } from "../views/SetupView";
import { NotFoundView } from "../views/NotFoundView";

const RunsHistoryView = lazy(() =>
  import("../views/RunsHistoryView").then((m) => ({ default: m.RunsHistoryView }))
);
const CompareRunsView = lazy(() =>
  import("../views/CompareRunsView").then((m) => ({ default: m.CompareRunsView }))
);

const TradeoffsView = lazy(() =>
  import("../views/TradeoffsView").then((m) => ({ default: m.TradeoffsView }))
);
const EffectsView = lazy(() =>
  import("../views/EffectsView").then((m) => ({ default: m.EffectsView }))
);

export const routes: RouteObject[] = [
  {
    path: "/",
    element: <Shell />,
    children: [
      {
        index: true,
        element: <RecommendationView />,
      },
      {
        path: "leaderboard",
        element: <LeaderboardView />,
      },
      {
        path: "sweet-spot",
        element: <SweetSpotView />,
      },
      {
        path: "release",
        element: <ReleaseAssuranceView />,
      },
      {
        path: "reliability",
        element: <ReliabilityView />,
      },
      {
        path: "evidence",
        element: <EvidenceView />,
      },
      {
        path: "setup",
        element: <SetupView />,
      },
      {
        path: "runs",
        element: (
          <Suspense fallback={<div>Loading view</div>}>
            <RunsHistoryView />
          </Suspense>
        ),
      },
      {
        path: "compare",
        element: (
          <Suspense fallback={<div>Loading view</div>}>
            <CompareRunsView />
          </Suspense>
        ),
      },
      {
        path: "tradeoffs",
        element: (
          <Suspense fallback={<div>Loading view</div>}>
            <TradeoffsView />
          </Suspense>
        ),
      },
      {
        path: "effects",
        element: (
          <Suspense fallback={<div>Loading view</div>}>
            <EffectsView />
          </Suspense>
        ),
      },
      {
        path: "search-log",
        element: <SearchLogView />,
      },
      {
        path: "config/:configId",
        element: <ConfigDetailView />,
      },
      {
        path: "what-if",
        element: <WhatIfView />,
      },
      {
        path: "*",
        element: <NotFoundView />,
      },
    ],
  },
];

export const router = createBrowserRouter(routes);
