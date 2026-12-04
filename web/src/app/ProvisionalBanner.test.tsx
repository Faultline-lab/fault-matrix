import { describe, it, expect, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";
import { routes } from "./router";
import { PROVISIONAL_TEXT, type ProvisionalReason } from "../lib/wording";
import type { StatusResponse } from "../api/queries";

describe("Provisional Banner", () => {
  let queryClient: QueryClient;

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
  });

  function renderRouteWithProvisional(
    initialEntry: string,
    provisional: boolean,
    provisionalReason: ProvisionalReason = null
  ) {
    const status: StatusResponse = {
      fault_matrix_version: "0.1.0",
      schema_version: 3,
      sha256: "sha-test",
      modified_utc: "2026-11-16T08:21:05Z",
      provisional,
      provisional_reason: provisionalReason,
      warnings: [],
      reload_warning: null,
      searcher: {
        name: "racing",
        version: null,
        seed: 0,
        reason: null,
        stop_reason: null,
        seconds_per_trial: null,
      },
    };

    queryClient.setQueryData(["status"], status);

    const router = createMemoryRouter(routes, {
      initialEntries: [initialEntry],
    });

    return render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    );
  }

  const allRoutes = [
    "/",
    "/leaderboard",
    "/tradeoffs",
    "/effects",
    "/search-log",
    "/config/matrix-test-1",
    "/what-if",
    "/unknown-path-for-404",
  ];

  it.each(allRoutes)(
    "present on route %s when status.provisional is true",
    (route) => {
      renderRouteWithProvisional(route, true, "budget_stop");

      const banner = screen.getByRole("status");
      expect(banner).toBeDefined();
      expect(banner.textContent).toContain("Provisional:");
      expect(banner.textContent).toBe(PROVISIONAL_TEXT.budget_stop);
    }
  );

  it("checks exact sentence for provisional_reason = budget_stop", () => {
    renderRouteWithProvisional("/", true, "budget_stop");

    const banner = screen.getByRole("status");
    expect(banner.textContent).toBe(
      "Provisional: the search stopped at its budget before it finished. Run fault-matrix run again to continue from the cache."
    );
  });

  it("checks exact sentence for provisional_reason = changed_demand", () => {
    renderRouteWithProvisional("/", true, "changed_demand");

    const banner = screen.getByRole("status");
    expect(banner.textContent).toBe(
      "Provisional: the demand differs from the one that was searched."
    );
  });

  it("checks exact sentence for provisional_reason = null", () => {
    renderRouteWithProvisional("/", true, null);

    const banner = screen.getByRole("status");
    expect(banner.textContent).toBe("Provisional: reason unknown.");
  });

  it("an unexpected reason string renders the reason-unknown sentence, never an empty banner", () => {
    // The API can send a reason this page does not know; the banner must still explain.
    renderRouteWithProvisional("/", true, "runner_stop" as ProvisionalReason);

    expect(screen.getByRole("status").textContent).toBe(
      "Provisional: reason unknown."
    );
  });

  it("absent when status.provisional is false", () => {
    renderRouteWithProvisional("/", false, null);

    expect(screen.queryByRole("status")).toBeNull();
  });
});
