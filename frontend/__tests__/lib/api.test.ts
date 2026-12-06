import { ApiError, ApiUnreachableError, apiRequest, apiUrl, describeApiError, toNumber } from "@/lib/api";

const respond = (status: number, payload?: unknown, statusText = "") =>
  ({ ok: status < 400, status, statusText, json: async () => payload }) as Response;

afterEach(() => {
  jest.restoreAllMocks();
});

describe("apiUrl", () => {
  it("joins the base, normalises the leading slash and drops empty query values", () => {
    expect(apiUrl("/v1/accounts/")).toBe("/v1/accounts/");
    expect(apiUrl("v1/accounts/")).toBe("/v1/accounts/");
    expect(apiUrl("/v1/cashflow/summary", { month: "2026-01", kind: undefined, empty: "", limit: 5 })).toBe(
      "/v1/cashflow/summary?month=2026-01&limit=5",
    );
    expect(apiUrl("/v1/x?a=1", { b: true })).toBe("/v1/x?a=1&b=true");
  });
});

describe("apiRequest", () => {
  it("sends JSON bodies with a content type and parses JSON responses", async () => {
    const fetchMock = jest.fn(async () => respond(200, { id: 1 }));
    global.fetch = fetchMock as unknown as typeof fetch;

    await expect(apiRequest<{ id: number }>("/v1/things", { method: "POST", json: { name: "x" } })).resolves.toEqual({
      id: 1,
    });
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/v1/things");
    expect(init.method).toBe("POST");
    expect(init.body).toBe(JSON.stringify({ name: "x" }));
    expect(init.headers).toEqual({ "Content-Type": "application/json" });
  });

  it("returns undefined for 204", async () => {
    global.fetch = jest.fn(async () => respond(204)) as unknown as typeof fetch;
    await expect(apiRequest("/v1/things/1", { method: "DELETE" })).resolves.toBeUndefined();
  });

  it("raises ApiError with FastAPI's string detail", async () => {
    global.fetch = jest.fn(async () => respond(409, { detail: "Budget name already exists" })) as unknown as typeof fetch;
    const error = (await apiRequest("/v1/budgets/").catch((e) => e)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(409);
    expect(error.message).toBe("Budget name already exists");
  });

  it("joins validation error messages", async () => {
    global.fetch = jest.fn(async () =>
      respond(422, { detail: [{ loc: ["body", "amount"], msg: "must be positive" }, { msg: "name required" }] }),
    ) as unknown as typeof fetch;
    await expect(apiRequest("/v1/budgets/")).rejects.toThrow("must be positive; name required");
  });

  it("falls back to the status when there is no detail", async () => {
    global.fetch = jest.fn(async () => respond(503, {})) as unknown as typeof fetch;
    await expect(apiRequest("/v1/cashflow/summary")).rejects.toThrow("Request failed (503)");
  });

  it("raises ApiUnreachableError with readable copy when the request never lands", async () => {
    global.fetch = jest.fn(async () => {
      throw new TypeError("Failed to fetch");
    }) as unknown as typeof fetch;
    const error = await apiRequest("/v1/accounts/").catch((e) => e);
    expect(error).toBeInstanceOf(ApiUnreachableError);
    expect(describeApiError(error)).toMatch(/Can't reach the Canopy API/);
  });
});

describe("toNumber", () => {
  it("parses Decimal strings and keeps missing values distinct from zero", () => {
    expect(toNumber("1234.50")).toBe(1234.5);
    expect(toNumber(-2)).toBe(-2);
    expect(toNumber("0")).toBe(0);
    expect(toNumber(null)).toBeNull();
    expect(toNumber(undefined)).toBeNull();
    expect(toNumber("")).toBeNull();
    expect(toNumber("n/a")).toBeNull();
  });
});
