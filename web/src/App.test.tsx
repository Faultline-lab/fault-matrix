import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, act } from "@testing-library/react";
import { App } from "./App";
import { resetSessionForTests, markSessionEnded } from "./api/session";
import { createQueryClient } from "./api/queries";

describe("App", () => {
  beforeEach(() => {
    resetSessionForTests();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    resetSessionForTests();
    vi.restoreAllMocks();
  });

  it("renders the dashboard shell and initial Overview view", async () => {
    const client = createQueryClient();
    client.setQueryData(["status"], {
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
    });

    render(<App client={client} />);

    expect(screen.getByRole("banner")).toBeDefined();
    expect(screen.getByText("Fault-Matrix")).toBeDefined();
    const heading = await screen.findByRole("heading", {
      level: 1,
      name: "Overview",
    });
    expect(heading).toBeDefined();
  });

  it("renders SessionEnded when session has ended", () => {
    const client = createQueryClient();
    render(<App client={client} />);

    act(() => {
      markSessionEnded();
    });

    expect(
      screen.getByRole("heading", { level: 1, name: "Session ended" })
    ).toBeDefined();
    expect(
      screen.getByText(
        "This dashboard session has ended. Open the URL printed by fault-matrix serve again."
      )
    ).toBeDefined();
  });
});
