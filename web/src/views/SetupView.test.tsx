import React from "react";
import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import {
  render,
  screen,
  fireEvent,
  waitFor,
  within,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router";
import type {
  ConfigCheck,
  ConfigDocumentResponse,
  ConfigSaveResponse,
  ConfigValidateResponse,
  JobStatusResponse,
  PlanSummary,
  WorkspaceProjectsResponse,
  WorkspaceResponse,
} from "../api/jobsQueries";
import { resetSessionForTests, useSessionEnded } from "../api/session";
import { SetupView } from "./SetupView";

const YAML_TEXT = `name: Demo\nagent:\n  command: [python, -m, agent]\n`;

const checks: ConfigCheck[] = [
  { name: "config", ok: true, detail: "The setup file parses." },
  { name: "agent command", ok: true, detail: "The command starts with python." },
];

const plan: PlanSummary = {
  combinations: 8,
  configurations: 8,
  race_scenarios: 64,
  held_out_scenarios: 8,
  smoke_runs: 8,
  worst_case_race_runs: 1080,
  confirmation_runs: 80,
};

const configDocFixture: ConfigDocumentResponse = {
  project: ".",
  yaml_text: YAML_TEXT,
  tests_file: "tests.yaml",
  tests_yaml: "tests: []\n",
  parsed: {
    name: "Demo",
    agent_mode: "command",
    agent_free: true,
    provider: null,
    command: ["python", "-m", "agent"],
    factors: { model: { cheap: {}, premium: {} } },
    incumbent: null,
    exclude: [],
    tests: [
      { id: "refund-01", weight: 1, task: "Refund order 1", expected: "approve", judge: [] },
    ],
    never: null,
    needs: {
      volume_per_month: 5000,
      must: [],
      prefer: [],
      money: null,
    },
    limits: { max_cost_usd: 25, max_runs: null, parallel: 4, timeout_s: 300 },
    judge: null,
  },
};

const saveResponse: ConfigSaveResponse = {
  project: ".",
  yaml_text: YAML_TEXT,
  valid: true,
  checks,
  plan,
};

const validateResponse: ConfigValidateResponse = {
  ok: true,
  checks,
  plan,
  error: null,
};

const baseJob: JobStatusResponse = {
  job_id: "job-1",
  project: ".",
  status: "awaiting_smoke_confirmation",
  stage: "pre_smoke",
  searcher: "auto",
  started_utc: "2026-12-03T12:00:00Z",
  finished_utc: null,
  round: 0,
  total_rounds: 4,
  configs_total: 8,
  configs_alive: 8,
  runs_completed: 0,
  runs_total_estimate: 1080,
  runs_cached: 0,
  spent_usd: 0,
  pre_smoke: {
    smoke_runs: 8,
    worst_case_race_runs: 1080,
    confirmation_runs: 80,
    agent_mode: "provider",
    may_be_paid: true,
    budget_usd: 25,
  },
  smoke: null,
  result_run_id: null,
  outcome: null,
  error: null,
  events: [],
};

const smokeJob: JobStatusResponse = {
  ...baseJob,
  status: "smoke",
  stage: "smoke",
};

const awaitingJob: JobStatusResponse = {
  ...baseJob,
  status: "awaiting_confirmation",
  stage: "awaiting_confirmation",
  spent_usd: 0.04,
  smoke: {
    ok: 8,
    incompatible: 0,
    not_run: 0,
    cost_usd: 0.04,
    mean_cost_per_run_usd: 0.005,
    projected_worst_case_cost_usd: 2.56,
    worst_case_race_runs: 1080,
    confirmation_runs: 80,
  },
};

const progressJob: JobStatusResponse = {
  ...baseJob,
  status: "searching",
  stage: "race",
  round: 2,
  configs_alive: 3,
  runs_completed: 120,
  runs_cached: 12,
  spent_usd: 0.75,
};

const cancelledJob: JobStatusResponse = {
  ...baseJob,
  status: "cancelled",
  stage: "cancelled",
  finished_utc: "2026-12-03T12:05:00Z",
};

let workspace: WorkspaceResponse;
let projects: WorkspaceProjectsResponse;
let configDoc: ConfigDocumentResponse;
let calls: Array<{ url: string; method: string; body: unknown }>;
let jobStatus: JobStatusResponse;
let confirmResponse: JobStatusResponse;
let fetchMock: ReturnType<typeof vi.fn>;

function json(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function installFetchMock() {
  calls = [];
  fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url =
      typeof input === "string"
        ? input
        : input instanceof URL
          ? input.toString()
          : input.url;
    const rawMethod =
      init?.method ??
      (typeof input === "object" && "method" in input ? input.method : "GET");
    const method = rawMethod.toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : null;
    calls.push({ url, method, body });

    const path = url.split("?")[0];
    if (method === "GET" && path === "/api/workspace") {
      return json(workspace);
    }
    if (method === "GET" && path === "/api/workspace/projects") {
      return json(projects);
    }
    if (method === "GET" && path === "/api/workspace/config") {
      return json(configDoc);
    }
    if (method === "PUT" && path === "/api/workspace/config") {
      return json(saveResponse);
    }
    if (method === "POST" && path === "/api/workspace/validate") {
      return json(validateResponse);
    }
    if (method === "POST" && path === "/api/workspace/demo") {
      return json({ ...saveResponse, project: (body as { project?: string })?.project ?? "." });
    }
    if (method === "POST" && path === "/api/jobs") {
      return json(baseJob, 202);
    }
    if (method === "POST" && path === "/api/jobs/job-1/confirm") {
      jobStatus = confirmResponse;
      return json(confirmResponse);
    }
    if (method === "POST" && path === "/api/jobs/job-1/cancel") {
      jobStatus = cancelledJob;
      return json(cancelledJob);
    }
    if (method === "GET" && path === "/api/jobs/job-1") {
      return json(jobStatus);
    }
    return json(
      { error: { code: "not_found", message: "Not found." } },
      404
    );
  });
  vi.stubGlobal("fetch", fetchMock);
}

class FakeEventSource {
  static instances: FakeEventSource[] = [];
  url: string;
  closed = false;
  private listeners = new Map<string, Set<(event: MessageEvent) => void>>();

  constructor(url: string) {
    this.url = url;
    FakeEventSource.instances.push(this);
  }

  addEventListener(type: string, listener: (event: MessageEvent) => void) {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set());
    this.listeners.get(type)!.add(listener);
  }

  removeEventListener(type: string, listener: (event: MessageEvent) => void) {
    this.listeners.get(type)?.delete(listener);
  }

  close() {
    this.closed = true;
  }

  emit(type: string, data: unknown) {
    for (const listener of this.listeners.get(type) ?? []) {
      listener(new MessageEvent(type, { data: JSON.stringify(data) }));
    }
  }

  onerror: ((event: Event) => void) | null = null;
}

function renderView() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const router = createMemoryRouter(
    [{ path: "/setup", element: <SetupView /> }],
    { initialEntries: ["/setup"] }
  );
  return render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
}

async function openWizard() {
  await screen.findByRole("heading", { level: 1, name: "Setup & Run" });
  await screen.findByText("Step 1 of 4");
}

function lastCall(method: string, path: string) {
  return calls.filter((call) => call.method === method && call.url.split("?")[0] === path).at(-1);
}

describe("Setup & Run", () => {
  beforeEach(() => {
    resetSessionForTests();
    workspace = {
      workspace_name: "launch",
      active_run_id: null,
      active_project: ".",
      has_results: false,
      write_enabled: true,
      active_job_id: null,
    };
    projects = {
      projects: [
        {
          project: ".",
          name: "launch",
          has_config: true,
          has_results: false,
          config_file: "faultmatrix.yaml",
        },
      ],
    };
    jobStatus = baseJob;
    confirmResponse = smokeJob;
    configDoc = structuredClone(configDocFixture);
    FakeEventSource.instances = [];
    vi.stubGlobal("EventSource", FakeEventSource);
    installFetchMock();
  });

  afterEach(() => {
    resetSessionForTests();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("renders the setup heading, project selector, four wizard steps and the YAML tab", async () => {
    renderView();
    await openWizard();

    expect(screen.getByRole("combobox", { name: "Project folder" })).toBeDefined();
    expect(screen.getByRole("tab", { name: "Step wizard" })).toBeDefined();
    expect(screen.getByRole("tab", { name: "YAML editor" })).toBeDefined();

    const steps = screen.getByRole("navigation", { name: "Setup steps" });
    for (const step of ["Agent", "Factors & options", "Tests", "Needs & limits"]) {
      expect(within(steps).getByRole("button", { name: step })).toBeDefined();
    }

    // The provider key is a variable name, never a raw key value.
    fireEvent.click(screen.getByRole("radio", { name: "Provider API" }));
    expect(screen.getByLabelText("API key environment variable")).toBeDefined();
    expect(document.querySelector('input[type="password"]')).toBeNull();
  });

  it("shows a read-only notice and disables every write action when write_enabled is false", async () => {
    workspace.write_enabled = false;
    renderView();
    await openWizard();

    expect(await screen.findByText("Read-only workspace")).toBeDefined();
    expect(
      (screen.getByRole("button", { name: "Create offline demo" }) as HTMLButtonElement)
        .disabled
    ).toBe(true);
    expect(
      (screen.getByRole("button", { name: "Run search" }) as HTMLButtonElement)
        .disabled
    ).toBe(true);
  });

  it("marks the session ended when a setup request returns 401", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({
              error: { code: "unauthorized", message: "Unauthorized." },
            }),
            {
              status: 401,
              headers: { "Content-Type": "application/json" },
            }
          )
      )
    );

    function SessionProbe() {
      const ended = useSessionEnded();
      return <span>{ended ? "session ended" : "session active"}</span>;
    }

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const router = createMemoryRouter(
      [{ path: "/setup", element: <SetupView /> }],
      { initialEntries: ["/setup"] }
    );
    render(
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
        <SessionProbe />
      </QueryClientProvider>
    );

    expect(await screen.findByText("session ended")).toBeDefined();
  });

  it("creates the one-click offline demo in its own folder and reloads the setup", async () => {
    renderView();
    await openWizard();

    fireEvent.click(screen.getByRole("button", { name: "Create offline demo" }));

    await waitFor(() => expect(lastCall("POST", "/api/workspace/demo")).toBeDefined());
    expect(lastCall("POST", "/api/workspace/demo")?.body).toEqual({
      project: "fault-matrix-demo",
      force: false,
    });
    expect(await screen.findByText(/Created the offline demo/)).toBeDefined();
    await waitFor(() =>
      expect(
        calls.some(
          (call) =>
            call.method === "GET" &&
            call.url.startsWith("/api/workspace/config?") &&
            call.url.includes("fault-matrix-demo")
        )
      ).toBe(true)
    );
  });

  it("creates a new project from the wizard and sends an argv command with a free flag", async () => {
    renderView();
    await openWizard();

    fireEvent.change(screen.getByLabelText("New project folder"), {
      target: { value: "my-agent" },
    });
    fireEvent.change(screen.getByLabelText("Setup name"), {
      target: { value: "My agent" },
    });
    fireEvent.click(screen.getByRole("radio", { name: "Command (argv)" }));
    fireEvent.change(screen.getByLabelText("Command arguments (one per line)"), {
      target: { value: "python\n-m\nagent\n--model={model}" },
    });
    const freeCheckbox = screen.getByRole("checkbox", {
      name: /This command agent is free/,
    });
    fireEvent.change(freeCheckbox, { target: { checked: true } });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Save setup" }));

    await waitFor(() => expect(lastCall("PUT", "/api/workspace/config")).toBeDefined());
    const body = lastCall("PUT", "/api/workspace/config")?.body as {
      project: string;
      spec: {
        name: string;
        agent: { provider: unknown; command: string[]; free: boolean };
      };
    };
    expect(body.project).toBe("my-agent");
    expect(body.spec.name).toBe("My agent");
    expect(body.spec.agent).toEqual({
      provider: null,
      command: ["python", "-m", "agent", "--model={model}"],
      free: true,
    });
    expect(await screen.findByText("Saved faultmatrix.yaml.")).toBeDefined();
  });

  it("keeps the existing rules, exclusions, factor arguments and needs the form does not edit", async () => {
    const parsed = configDoc.parsed!;
    parsed.needs.must = [
      { fact: "residency", in: ["eu"], not_in: null },
      {
        metric: "correctness",
        min: 0.9,
        max: null,
        confidence: null,
        scope: "scenario_set",
      },
    ];
    parsed.needs.prefer = [{ metric: "net_value_per_month", tie: null }];
    parsed.never = [{ id: "refund-needs-approval" }];
    parsed.factors = { model: { cheap: { residency: "eu" }, premium: {} } };

    renderView();
    await openWizard();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Save setup" }));

    await waitFor(() => expect(lastCall("PUT", "/api/workspace/config")).toBeDefined());
    const spec = (
      lastCall("PUT", "/api/workspace/config")?.body as {
        spec: {
          try_factors: Record<string, Record<string, unknown>>;
          never: unknown;
          needs: {
            data_may_go: string[] | null;
            minimum_correct: number | null;
            must: unknown[];
          };
        };
      }
    ).spec;

    expect(spec.needs.data_may_go).toEqual(["eu"]);
    expect(spec.needs.minimum_correct).toBe(0.9);
    expect(spec.needs.must).toEqual([]);
    expect(spec.never).toEqual([{ id: "refund-needs-approval" }]);
    expect(spec.try_factors.model?.cheap).toEqual({ residency: "eu" });
  });

  it("validates YAML without writing it and shows the checks and plan", async () => {
    renderView();
    await openWizard();

    fireEvent.click(screen.getByRole("tab", { name: "YAML editor" }));
    const editor = await screen.findByLabelText("faultmatrix.yaml");
    fireEvent.change(editor, { target: { value: "name: Changed\n" } });
    fireEvent.click(screen.getByRole("button", { name: "Validate YAML" }));

    await waitFor(() =>
      expect(lastCall("POST", "/api/workspace/validate")).toBeDefined()
    );
    expect(lastCall("POST", "/api/workspace/validate")?.body).toEqual({
      project: ".",
      yaml_text: "name: Changed\n",
    });

    const checkList = await screen.findByRole("list", {
      name: "Configuration checks",
    });
    expect(within(checkList).getByText("config")).toBeDefined();
    expect(within(checkList).getByText("agent command")).toBeDefined();
    expect(screen.getByText("Worst-case race runs")).toBeDefined();
    expect(screen.getByText("1,080")).toBeDefined();
  });

  it("saves YAML through PUT /api/workspace/config", async () => {
    renderView();
    await openWizard();

    fireEvent.click(screen.getByRole("tab", { name: "YAML editor" }));
    const editor = await screen.findByLabelText("faultmatrix.yaml");
    fireEvent.change(editor, { target: { value: "name: Saved\n" } });
    fireEvent.click(screen.getByRole("button", { name: "Save YAML" }));

    await waitFor(() => expect(lastCall("PUT", "/api/workspace/config")).toBeDefined());
    expect(lastCall("PUT", "/api/workspace/config")?.body).toEqual({
      project: ".",
      yaml_text: "name: Saved\n",
      overwrite: true,
    });
    expect(await screen.findByText("Saved faultmatrix.yaml.")).toBeDefined();
  });

  it("requires pre-smoke confirmation before any smoke runs for a potentially paid agent", async () => {
    renderView();
    await openWizard();

    fireEvent.click(screen.getByRole("button", { name: "Run search" }));

    expect(
      await screen.findByText("Confirm smoke runs before any paid call")
    ).toBeDefined();
    expect(screen.queryByRole("button", { name: "Confirm smoke runs" })).not.toBeNull();
    // No smoke or confirm call happened before the click.
    expect(
      calls.some(
        (call) => call.method === "POST" && call.url.includes("/api/jobs/job-1/confirm")
      )
    ).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Confirm smoke runs" }));

    await waitFor(() =>
      expect(lastCall("POST", "/api/jobs/job-1/confirm")).toBeDefined()
    );
    expect(lastCall("POST", "/api/jobs/job-1/confirm")?.body).toEqual({
      confirm: true,
      budget_usd: null,
    });
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Confirm smoke runs" })).toBeNull()
    );
    await waitFor(() =>
      expect(FakeEventSource.instances.at(-1)?.url).toBe("/api/jobs/job-1/events")
    );
  });

  it("shows measured and projected cost at the post-smoke Confirm-before-Spend gate", async () => {
    confirmResponse = awaitingJob;
    renderView();
    await openWizard();

    fireEvent.click(screen.getByRole("button", { name: "Run search" }));
    await screen.findByText("Confirm smoke runs before any paid call");
    fireEvent.click(screen.getByRole("button", { name: "Confirm smoke runs" }));

    expect(await screen.findByText("Confirm before spend")).toBeDefined();
    const measured = screen.getByText("Measured smoke cost").closest("div")!;
    expect(within(measured).getByText("$0.0400")).toBeDefined();
    const mean = screen.getByText("Mean cost per run").closest("div")!;
    expect(within(mean).getByText("$0.00500")).toBeDefined();
    const projected = screen
      .getByText("Projected worst-case cost")
      .closest("div")!;
    expect(within(projected).getByText("$2.56")).toBeDefined();
    expect(screen.getByText("8 ok, 0 incompatible, 0 not run")).toBeDefined();

    fireEvent.click(screen.getByRole("button", { name: "Confirm and start search" }));
    await waitFor(() =>
      expect(lastCall("POST", "/api/jobs/job-1/confirm")).toBeDefined()
    );
    expect(lastCall("POST", "/api/jobs/job-1/confirm")?.body).toEqual({
      confirm: true,
      budget_usd: null,
    });
  });

  it("falls back to GET polling when the browser has no EventSource", async () => {
    vi.stubGlobal("EventSource", undefined);
    workspace.active_job_id = "job-1";
    jobStatus = smokeJob;
    renderView();

    await waitFor(() =>
      expect(
        calls.filter(
          (call) =>
            call.method === "GET" &&
            call.url.split("?")[0] === "/api/jobs/job-1"
        ).length
      ).toBeGreaterThanOrEqual(1)
    );
    expect(FakeEventSource.instances.length).toBe(0);

    jobStatus = progressJob;
    expect(
      await screen.findByText("Round 2 of 4", {}, { timeout: 4000 })
    ).toBeDefined();
  });

  it("streams live progress over SSE and cancels the active job", async () => {
    workspace.active_job_id = "job-1";
    jobStatus = progressJob;
    renderView();

    const progress = await screen.findByRole("status", { name: "Search progress" });
    expect(within(progress).getByText("Round 2 of 4")).toBeDefined();
    expect(within(progress).getByText("3 of 8")).toBeDefined();
    expect(within(progress).getByText("120 of 1,080")).toBeDefined();
    expect(within(progress).getByText("$0.750")).toBeDefined();

    await waitFor(() =>
      expect(FakeEventSource.instances.at(-1)?.url).toBe("/api/jobs/job-1/events")
    );
    FakeEventSource.instances.at(-1)!.emit("progress", {
      seq: 14,
      kind: "run_done",
      status: "searching",
      stage: "race",
    });

    fireEvent.click(screen.getByRole("button", { name: "Cancel job" }));
    await waitFor(() => expect(lastCall("POST", "/api/jobs/job-1/cancel")).toBeDefined());
    expect(await screen.findByText("Search cancelled.")).toBeDefined();
  });
});
