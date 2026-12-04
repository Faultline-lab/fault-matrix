import createClient from "openapi-fetch";
import type { paths, components } from "./schema";
import { markSessionEnded } from "./session";

export type FieldError = components["schemas"]["FieldError"];

export class ApiError extends Error {
  status: number;
  code: string;
  fields?: FieldError[];

  constructor(message: string, status: number, code: string, fields?: FieldError[]) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.fields = fields;
  }
}

function extractError(error: unknown): { message: string; code: string; fields?: FieldError[] } | null {
  if (typeof error === "object" && error !== null) {
    const obj = error as Record<string, unknown>;
    if (typeof obj.error === "object" && obj.error !== null) {
      const errDetail = obj.error as Record<string, unknown>;
      if (typeof errDetail.message === "string" && errDetail.message.trim().length > 0) {
        return {
          message: errDetail.message,
          code: typeof errDetail.code === "string" ? errDetail.code : "error",
          fields: Array.isArray(errDetail.fields) ? (errDetail.fields as FieldError[]) : undefined,
        };
      }
    }
    if (typeof obj.message === "string" && obj.message.trim().length > 0) {
      return {
        message: obj.message,
        code: typeof obj.code === "string" ? obj.code : "error",
        fields: Array.isArray(obj.fields) ? (obj.fields as FieldError[]) : undefined,
      };
    }
  }
  return null;
}

export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.data !== undefined) {
    return result.data;
  }

  const status = result.response?.status ?? 0;
  const extracted = extractError(result.error);

  if (extracted) {
    throw new ApiError(extracted.message, status, extracted.code, extracted.fields);
  }

  throw new ApiError("The server did not answer.", status, "unknown");
}

function handleAuthResponse(response: Response) {
  if (response.status === 401) {
    markSessionEnded();
  }
}

export async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  let headers = init?.headers;
  if (init?.body != null) {
    const next = new Headers(init.headers);
    if (!next.has("Content-Type")) {
      next.set("Content-Type", "application/json");
      headers = next;
    }
  }
  const response = await globalThis.fetch(url, {
    credentials: "same-origin",
    ...init,
    headers,
  });
  handleAuthResponse(response);
  if (response.ok) {
    let data: T;
    try {
      data = (await response.json()) as T;
    } catch {
      throw new ApiError("The server returned invalid JSON.", response.status, "invalid_json");
    }
    return unwrap<T>({ data, response });
  }
  let error: unknown;
  try {
    error = await response.json();
  } catch {
    error = undefined;
  }
  return unwrap<T>({ error, response });
}

export const api = createClient<paths>({
  baseUrl: "/",
  credentials: "same-origin",
  // Looked up at call time so tests can replace the global fetch.
  fetch: (request) => globalThis.fetch(request),
});

api.use({
  onResponse({ response }) {
    handleAuthResponse(response);
  },
});
