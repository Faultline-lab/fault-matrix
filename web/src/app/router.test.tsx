import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";
import { routes } from "./router";
import type { StatusResponse } from "../api/queries";

describe("Router & Views", () => {
  let queryClient: QueryClient;

  beforeEach(() => {
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const status: StatusResponse = {
      fault_matrix_version: "0.1.0",
      schema_version: 3,
      sha256: "sha-test",
      modified_utc: "2026-11-16T08:21:05Z",
      provisional: false,
      provisional_reason: null,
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
  });

  function renderAt(path: string) {
    const router = createMemoryRouter(routes, {
      initialEntries: [path],
    });

    return render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    );
  }

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  function json(data: unknown, status = 200): Response {
    return new Response(JSON.stringify(data), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  }

  it("renders Setup & Run heading on '/setup' and registers its title", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url =
          typeof input === "string"
            ? input
            : input instanceof URL
              ? input.toString()
              : input.url;
        const path = url.split("?")[0];
        if (path === "/api/workspace") {
          return json({
            workspace_name: "launch",
            active_run_id: null,
            active_project: ".",
            has_results: false,
            write_enabled: true,
            active_job_id: null,
          });
        }
        if (path === "/api/workspace/projects") {
          return json({
            projects: [
              {
                project: ".",
                name: "launch",
                has_config: false,
                has_results: false,
                config_file: "faultmatrix.yaml",
              },
            ],
          });
        }
        if (path === "/api/workspace/config") {
          return json(
            { error: { code: "not_found", message: "No setup file." } },
            404
          );
        }
        return json(
          { error: { code: "not_found", message: "Not found." } },
          404
        );
      })
    );

    renderAt("/setup");
    const heading = await screen.findByRole("heading", {
      level: 1,
      name: "Setup & Run",
    });
    expect(heading).toBeDefined();
    expect(document.title).toBe("Setup & Run - Fault-Matrix");
  });

  it("renders Overview heading on '/'", async () => {
    renderAt("/");
    const heading = await screen.findByRole("heading", {
      level: 1,
      name: "Overview",
    });
    expect(heading).toBeDefined();
    expect(document.title).toBe("Overview - Fault-Matrix");
  });

  it("renders Leaderboard heading on '/leaderboard'", async () => {
    renderAt("/leaderboard");
    const heading = await screen.findByRole("heading", {
      level: 1,
      name: "Leaderboard",
    });
    expect(heading).toBeDefined();
    expect(document.title).toBe("Leaderboard - Fault-Matrix");
  });

  it("renders Release Assurance heading on '/release'", async () => {
    renderAt("/release");
    const heading = await screen.findByRole("heading", {
      level: 1,
      name: "Release Assurance",
    });
    expect(heading).toBeDefined();
    expect(document.title).toBe("Release Assurance - Fault-Matrix");
  });

  it("renders Stress & Reliability heading on '/reliability'", async () => {
    renderAt("/reliability");
    const heading = await screen.findByRole("heading", {
      level: 1,
      name: "Stress & Reliability",
    });
    expect(heading).toBeDefined();
    expect(document.title).toBe("Stress & Reliability - Fault-Matrix");
  });

  it("renders Outputs heading on '/evidence'", async () => {
    renderAt("/evidence");
    const heading = await screen.findByRole("heading", {
      level: 1,
      name: "Outputs",
    });
    expect(heading).toBeDefined();
    expect(document.title).toBe("Outputs - Fault-Matrix");
  });

  it("renders Trade-offs heading on '/tradeoffs' via lazy loading", async () => {
    renderAt("/tradeoffs");
    const heading = await screen.findByRole(
      "heading",
      { level: 1, name: "Trade-offs" },
      { timeout: 5000 }
    );
    expect(heading).toBeDefined();
    expect(document.title).toBe("Trade-offs - Fault-Matrix");
  });

  it("renders Factor effects heading on '/effects' via lazy loading", async () => {
    renderAt("/effects");
    const heading = await screen.findByRole(
      "heading",
      { level: 1, name: "Factor effects" },
      { timeout: 5000 }
    );
    expect(heading).toBeDefined();
    expect(document.title).toBe("Factor effects - Fault-Matrix");
  });

  it("renders Experiments heading on '/search-log'", async () => {
    renderAt("/search-log");
    const heading = await screen.findByRole("heading", {
      level: 1,
      name: "Experiments",
    });
    expect(heading).toBeDefined();
    expect(document.title).toBe("Experiments - Fault-Matrix");
  });

  it("renders Failure Analysis heading on '/config/:configId'", async () => {
    renderAt("/config/test-cfg-123");
    const heading = await screen.findByRole("heading", {
      level: 1,
      name: "Failure Analysis",
    });
    expect(heading).toBeDefined();
    expect(document.title).toBe("Failure Analysis - Fault-Matrix");
  });

  it("renders What-if Analysis heading on '/what-if'", async () => {
    renderAt("/what-if");
    const heading = await screen.findByRole("heading", {
      level: 1,
      name: "What-if Analysis",
    });
    expect(heading).toBeDefined();
    expect(document.title).toBe("What-if Analysis - Fault-Matrix");
  });

  it("renders the Runs heading on '/runs'", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url =
          typeof input === "string"
            ? input
            : input instanceof URL
              ? input.toString()
              : input.url;
        const path = url.split("?")[0];
        if (path === "/api/workspace") {
          return json({
            workspace_name: "launch",
            active_run_id: null,
            active_project: null,
            has_results: false,
            write_enabled: true,
            active_job_id: null,
          });
        }
        if (path === "/api/workspace/runs") {
          return json({ items: [], total: 0, offset: 0, limit: 500 });
        }
        return json(
          { error: { code: "not_found", message: "Not found." } },
          404
        );
      })
    );

    renderAt("/runs");
    const heading = await screen.findByRole(
      "heading",
      {
        level: 1,
        name: "Runs",
      },
      { timeout: 5000 }
    );
    expect(heading).toBeDefined();
    expect(document.title).toBe("Runs - Fault-Matrix");
  });

  it("renders the Compare runs heading on '/compare'", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url =
          typeof input === "string"
            ? input
            : input instanceof URL
              ? input.toString()
              : input.url;
        const path = url.split("?")[0];
        if (path === "/api/workspace") {
          return json({
            workspace_name: "launch",
            active_run_id: null,
            active_project: null,
            has_results: false,
            write_enabled: true,
            active_job_id: null,
          });
        }
        if (path === "/api/workspace/runs") {
          return json({ items: [], total: 0, offset: 0, limit: 500 });
        }
        return json(
          { error: { code: "not_found", message: "Not found." } },
          404
        );
      })
    );

    renderAt("/compare");
    const heading = await screen.findByRole(
      "heading",
      {
        level: 1,
        name: "Compare runs",
      },
      { timeout: 5000 }
    );
    expect(heading).toBeDefined();
    expect(document.title).toBe("Compare runs - Fault-Matrix");
  });

  it("an unknown path renders the not-found view inside the shell with a link home", async () => {
    renderAt("/does-not-exist");

    // Shell header is present
    expect(screen.getByRole("banner")).toBeDefined();

    // Not-found heading is present
    const heading = await screen.findByRole("heading", {
      level: 1,
      name: "Not found",
    });
    expect(heading).toBeDefined();
    expect(document.title).toBe("Not found - Fault-Matrix");

    // The address is unknown; nothing here is "being built".
    expect(screen.queryByText(/being built/)).toBeNull();
    expect(
      screen.getByText("This address is not part of the dashboard.")
    ).toBeDefined();

    // Link home is present
    const homeLink = screen.getByRole("link", { name: "Home" });
    expect(homeLink.getAttribute("href")).toBe("/");
  });
});
