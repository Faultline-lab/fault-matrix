import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, act } from "@testing-library/react";
import { App } from "../App";
import { markSessionEnded, resetSessionForTests } from "../api/session";
import { api } from "../api/client";
import { createQueryClient } from "../api/queries";

describe("SessionEnded", () => {
  beforeEach(() => {
    resetSessionForTests();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    resetSessionForTests();
    vi.restoreAllMocks();
  });

  it("after markSessionEnded the exact sentence is shown and the shell is gone", () => {
    const client = createQueryClient();
    render(<App client={client} />);

    // Before session ended: the shell header is present
    expect(screen.getByRole("banner")).toBeDefined();

    act(() => {
      markSessionEnded();
    });

    // After session ended:
    expect(screen.queryByRole("banner")).toBeNull();
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(screen.getByRole("heading", { level: 1, name: "Session ended" })).toBeDefined();
    expect(
      screen.getByText(
        "This dashboard session has ended. Open the URL printed by fault-matrix serve again."
      )
    ).toBeDefined();
  });

  it("after a 401 response the exact sentence is shown and the shell is gone", async () => {
    const client = createQueryClient();
    render(<App client={client} />);

    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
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

    await act(async () => {
      await api.GET("/api/status");
    });

    expect(screen.queryByRole("banner")).toBeNull();
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(screen.getByRole("heading", { level: 1, name: "Session ended" })).toBeDefined();
    expect(
      screen.getByText(
        "This dashboard session has ended. Open the URL printed by fault-matrix serve again."
      )
    ).toBeDefined();
  });
});
