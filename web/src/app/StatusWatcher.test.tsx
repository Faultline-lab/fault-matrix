import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, act, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StatusWatcher } from "./StatusWatcher";

describe("StatusWatcher", () => {
  let client: QueryClient;

  beforeEach(() => {
    client = new QueryClient({
      defaultOptions: {
        queries: {
          retry: false,
        },
      },
    });
  });

  it("first status shows no notice", () => {
    client.setQueryData(["status"], {
      sha256: "sha-initial",
      modified_utc: "2026-11-16T08:21:05Z",
      fault_matrix_version: "0.1.0",
      schema_version: 3,
      provisional: false,
      provisional_reason: null,
      warnings: [],
      reload_warning: null,
      searcher: null,
    });

    render(
      <QueryClientProvider client={client}>
        <StatusWatcher />
      </QueryClientProvider>
    );

    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByText(/results updated/i)).toBeNull();
  });

  it("second status with different sha256 shows 'Results updated' with the new time and invalidates queries", async () => {
    const invalidateSpy = vi.spyOn(client, "invalidateQueries");

    client.setQueryData(["status"], {
      sha256: "sha-1",
      modified_utc: "2026-11-16T08:21:05Z",
      fault_matrix_version: "0.1.0",
      schema_version: 3,
      provisional: false,
      provisional_reason: null,
      warnings: [],
      reload_warning: null,
      searcher: null,
    });

    render(
      <QueryClientProvider client={client}>
        <StatusWatcher />
      </QueryClientProvider>
    );

    expect(screen.queryByText(/results updated/i)).toBeNull();
    expect(invalidateSpy).not.toHaveBeenCalled();

    // Now update status to a different sha256
    await act(async () => {
      client.setQueryData(["status"], {
        sha256: "sha-2",
        modified_utc: "2026-11-16T08:30:00Z",
        fault_matrix_version: "0.1.0",
        schema_version: 3,
        provisional: false,
        provisional_reason: null,
        warnings: [],
        reload_warning: null,
        searcher: null,
      });
    });

    // TanStack Query notifies observers on a timer, so wait for it.
    await waitFor(() => expect(invalidateSpy).toHaveBeenCalledTimes(1));
    const notice = screen.getByRole("status");
    expect(notice.textContent).toContain("Results updated");
    expect(notice.textContent).toContain("Nov 16, 2026");
    expect(notice.textContent).toContain("8:30:00");
  });

  it("same sha256 shows nothing new and does not invalidate queries again", async () => {
    const invalidateSpy = vi.spyOn(client, "invalidateQueries");

    client.setQueryData(["status"], {
      sha256: "sha-fixed",
      modified_utc: "2026-11-16T08:21:05Z",
      fault_matrix_version: "0.1.0",
      schema_version: 3,
      provisional: false,
      provisional_reason: null,
      warnings: [],
      reload_warning: null,
      searcher: null,
    });

    render(
      <QueryClientProvider client={client}>
        <StatusWatcher />
      </QueryClientProvider>
    );

    expect(invalidateSpy).not.toHaveBeenCalled();

    // Re-set query data with identical sha256
    await act(async () => {
      client.setQueryData(["status"], {
        sha256: "sha-fixed",
        modified_utc: "2026-11-16T08:21:05Z",
        fault_matrix_version: "0.1.0",
        schema_version: 3,
        provisional: false,
        provisional_reason: null,
        warnings: [],
        reload_warning: null,
        searcher: null,
      });
    });

    expect(invalidateSpy).not.toHaveBeenCalled();
    expect(screen.queryByRole("status")).toBeNull();
  });
});
