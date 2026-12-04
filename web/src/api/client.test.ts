import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { api, unwrap, ApiError, requestJson } from "./client";
import { resetSessionForTests, useSessionEnded } from "./session";

describe("api client & unwrap", () => {
  beforeEach(() => {
    resetSessionForTests();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    resetSessionForTests();
    vi.restoreAllMocks();
  });

  it("marks session ended on a 401 response", async () => {
    const { result } = renderHook(() => useSessionEnded());
    expect(result.current).toBe(false);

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

    expect(result.current).toBe(true);
  });

  it("unwrap returns data on success", () => {
    const res = unwrap({
      data: { fault_matrix_version: "0.1.0" },
      response: new Response("", { status: 200 }),
    });
    expect(res).toEqual({ fault_matrix_version: "0.1.0" });
  });

  it("unwrap throws ApiError with server error.message", () => {
    expect(() =>
      unwrap({
        error: {
          error: {
            code: "not_found",
            message: "Configuration not found.",
          },
        },
        response: new Response("", { status: 404 }),
      })
    ).toThrowError(ApiError);

    try {
      unwrap({
        error: {
          error: {
            code: "not_found",
            message: "Configuration not found.",
          },
        },
        response: new Response("", { status: 404 }),
      });
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      const apiErr = err as ApiError;
      expect(apiErr.message).toBe("Configuration not found.");
      expect(apiErr.code).toBe("not_found");
      expect(apiErr.status).toBe(404);
    }
  });

  it("unwrap throws fallback message 'The server did not answer.' when body is not JSON", () => {
    try {
      unwrap({
        error: undefined,
        response: new Response("Bad Gateway", { status: 502 }),
      });
      expect.unreachable("should have thrown");
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      const apiErr = err as ApiError;
      expect(apiErr.message).toBe("The server did not answer.");
      expect(apiErr.status).toBe(502);
    }
  });

  it("unwrap throws fallback message when error is a non-object primitive", () => {
    try {
      unwrap({
        error: "Server Error",
        response: new Response("Server Error", { status: 500 }),
      });
      expect.unreachable("should have thrown");
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      const apiErr = err as ApiError;
      expect(apiErr.message).toBe("The server did not answer.");
      expect(apiErr.status).toBe(500);
    }
  });

  it("requestJson parses JSON, marks session ended on 401, and throws ApiError on failure", async () => {
    const { result } = renderHook(() => useSessionEnded());
    expect(result.current).toBe(false);

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: RequestInfo | URL) => {
        if (String(url).includes("/ok")) {
          return new Response(JSON.stringify({ ok: true }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response(
          JSON.stringify({ error: { code: "unauthorized", message: "Unauthorized." } }),
          { status: 401, headers: { "Content-Type": "application/json" } }
        );
      })
    );

    const okData = await requestJson<{ ok: boolean }>("/api/ok");
    expect(okData).toEqual({ ok: true });

    let caught: unknown;
    await act(async () => {
      try {
        await requestJson("/api/secret");
      } catch (err) {
        caught = err;
      }
    });
    expect(caught).toBeInstanceOf(ApiError);
    expect(caught).toMatchObject({ status: 401, code: "unauthorized" });
    expect(result.current).toBe(true);
  });

  it("requestJson sets Content-Type: application/json when a body is sent unless already set", async () => {
    const fetchMock = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) =>
        new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
    );
    vi.stubGlobal("fetch", fetchMock);

    await requestJson("/api/with-body", {
      method: "POST",
      body: JSON.stringify({ hello: "world" }),
    });
    const firstHeaders = new Headers(fetchMock.mock.calls[0]?.[1]?.headers);
    expect(firstHeaders.get("Content-Type")).toBe("application/json");

    await requestJson("/api/custom-ct", {
      method: "POST",
      headers: { "content-type": "text/plain" },
      body: "raw",
    });
    const secondHeaders = new Headers(fetchMock.mock.calls[1]?.[1]?.headers);
    expect(secondHeaders.get("Content-Type")).toBe("text/plain");

    await requestJson("/api/no-body");
    const thirdHeaders = new Headers(fetchMock.mock.calls[2]?.[1]?.headers);
    expect(thirdHeaders.has("Content-Type")).toBe(false);
  });

  it("requestJson throws a distinct ApiError when an ok response has malformed JSON", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("{not-json", { status: 200 }))
    );

    await expect(requestJson("/api/broken-json")).rejects.toMatchObject({
      name: "ApiError",
      status: 200,
      code: "invalid_json",
      message: "The server returned invalid JSON.",
    });
  });
});
