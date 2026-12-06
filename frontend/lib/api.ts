/**
 * The one way the browser talks to the Canopy API.
 *
 * ``NEXT_PUBLIC_API_URL`` is baked in at build time. Local development sets it
 * (e.g. ``http://localhost:8001``); the cluster leaves it empty so requests go
 * to the same origin (``/v1/...``, routed by the ingress).
 */

const RAW_BASE = process.env.NEXT_PUBLIC_API_URL ?? "";

/** API origin without a trailing slash; empty means same-origin. */
export const API_BASE = RAW_BASE.trim().replace(/\/+$/, "");

/** Absolute or same-origin URL for an API path such as ``/v1/accounts/``. */
export function apiUrl(path: string, query?: Record<string, string | number | boolean | null | undefined>): string {
  const normalized = path.startsWith("/") ? path : `/${path}`;
  let url = `${API_BASE}${normalized}`;
  if (query) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (value === undefined || value === null || value === "") continue;
      params.set(key, String(value));
    }
    const qs = params.toString();
    if (qs) url += `${url.includes("?") ? "&" : "?"}${qs}`;
  }
  return url;
}

/** An HTTP error from the API, carrying FastAPI's ``detail`` when present. */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

/** Raised when the request never reached the API (offline, CORS, wrong URL). */
export class ApiUnreachableError extends Error {
  constructor(cause?: unknown) {
    super(
      API_BASE
        ? `Can't reach the Canopy API at ${API_BASE}. Check that it is running and allows this origin.`
        : "Can't reach the Canopy API. Check that it is running.",
    );
    this.name = "ApiUnreachableError";
    if (cause !== undefined) (this as { cause?: unknown }).cause = cause;
  }
}

function detailMessage(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{loc, msg, type}, ...]
    const messages = detail
      .map((item) => (item && typeof item === "object" && "msg" in item ? String((item as { msg: unknown }).msg) : null))
      .filter((m): m is string => Boolean(m));
    return messages.length ? messages.join("; ") : null;
  }
  return null;
}

export interface ApiRequestInit extends Omit<RequestInit, "body" | "headers"> {
  headers?: Record<string, string>;
  /** Serialised as JSON with the matching Content-Type. */
  json?: unknown;
  /** Sent as-is (FormData for uploads). */
  body?: BodyInit | null;
  query?: Record<string, string | number | boolean | null | undefined>;
}

/**
 * Fetch ``path`` and parse JSON. Throws ``ApiError`` for non-2xx responses and
 * ``ApiUnreachableError`` when the network request itself fails. 204 returns
 * ``undefined``.
 */
export async function apiRequest<T>(path: string, init: ApiRequestInit = {}): Promise<T> {
  const { json, query, headers, body, ...rest } = init;
  const finalHeaders: Record<string, string> = { ...headers };
  let finalBody: BodyInit | null | undefined = body;
  if (json !== undefined) {
    finalHeaders["Content-Type"] = "application/json";
    finalBody = JSON.stringify(json);
  }

  let response: Response;
  try {
    response = await fetch(apiUrl(path, query), { ...rest, headers: finalHeaders, body: finalBody });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiUnreachableError(error);
  }

  if (!response.ok) {
    let detail: unknown;
    try {
      const payload = await response.json();
      detail = payload && typeof payload === "object" && "detail" in payload ? payload.detail : payload;
    } catch {
      detail = undefined;
    }
    const status = response.statusText ? `${response.status} ${response.statusText}` : String(response.status);
    const message = detailMessage(detail) ?? `Request failed (${status})`;
    throw new ApiError(response.status, message, detail);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  get: <T>(path: string, init?: Omit<ApiRequestInit, "method" | "json">) => apiRequest<T>(path, { ...init, method: "GET" }),
  post: <T>(path: string, json?: unknown, init?: Omit<ApiRequestInit, "method" | "json">) =>
    apiRequest<T>(path, { ...init, method: "POST", json }),
  put: <T>(path: string, json?: unknown, init?: Omit<ApiRequestInit, "method" | "json">) =>
    apiRequest<T>(path, { ...init, method: "PUT", json }),
  patch: <T>(path: string, json?: unknown, init?: Omit<ApiRequestInit, "method" | "json">) =>
    apiRequest<T>(path, { ...init, method: "PATCH", json }),
  delete: <T>(path: string, init?: Omit<ApiRequestInit, "method" | "json">) =>
    apiRequest<T>(path, { ...init, method: "DELETE" }),
};

/** A sentence a person can act on, for any error thrown by ``apiRequest``. */
export function describeApiError(error: unknown): string {
  if (error instanceof ApiError || error instanceof ApiUnreachableError) return error.message;
  if (error instanceof Error) return error.message;
  return "Something went wrong.";
}

/**
 * The API serialises Decimal amounts as JSON strings (``"1234.50"``) or
 * numbers. Returns a finite number, or ``null`` for missing / unparseable
 * values, so "no data" never silently becomes 0.
 */
export function toNumber(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) ? n : null;
}
