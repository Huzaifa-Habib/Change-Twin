import { describe, expect, it, vi } from "vitest";

import { MAX_RESULT_CHARS } from "../report/loadExample";
import {
  API_BASE,
  ApiError,
  createApiClient,
  describeHttpError,
  getJson,
  isCaseId,
  MAX_MESSAGE_CHARS,
} from "./client";

function fakeFetch(body: string, status = 200) {
  return vi.fn<typeof fetch>(() => Promise.resolve(new Response(body, { status })));
}

function errorBody(code: string, message: string): string {
  return JSON.stringify({ error: { code, message } });
}

describe("getJson", () => {
  it("GETs the path below /api with a time limit and parses the JSON", async () => {
    const fetchMock = fakeFetch('{"status": "ok"}');
    await expect(getJson("/health", fetchMock)).resolves.toEqual({ status: "ok" });
    expect(API_BASE).toBe("/api");
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/health");
    expect(init?.headers).toEqual({ Accept: "application/json" });
    expect(init?.signal).toBeInstanceOf(AbortSignal);
  });

  it("shows the API's own error message for an HTTP error", async () => {
    const fetchMock = fakeFetch(errorBody("not_found", "No stored result for case x."), 404);
    await expect(getJson("/results/x", fetchMock)).rejects.toEqual(
      new ApiError("No stored result for case x.", 404),
    );
  });

  it("reports a network failure without its raw text", async () => {
    const fetchMock = vi.fn<typeof fetch>(() =>
      Promise.reject(new TypeError("Failed to fetch secret detail")),
    );
    const error = await getJson("/results", fetchMock).catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).message).toContain("cannot be reached");
    expect((error as ApiError).message).not.toContain("secret");
    expect((error as ApiError).status).toBeNull();
  });

  it.each(["TimeoutError", "AbortError"])("reports a %s as a time-out", async (name) => {
    const fetchMock = vi.fn<typeof fetch>(() => Promise.reject(new DOMException("x", name)));
    await expect(getJson("/results", fetchMock)).rejects.toEqual(
      new ApiError("The API did not answer in time. Try again.", null),
    );
  });

  it("refuses an answer that is too large", async () => {
    const fetchMock = fakeFetch(" ".repeat(MAX_RESULT_CHARS + 1));
    await expect(getJson("/results/x", fetchMock)).rejects.toBeInstanceOf(ApiError);
  });

  it("raises SyntaxError for a body that is not JSON", async () => {
    await expect(getJson("/results/x", fakeFetch("<html>"))).rejects.toBeInstanceOf(SyntaxError);
  });
});

describe("describeHttpError", () => {
  it("uses the API message, shortened", () => {
    const long = "m".repeat(MAX_MESSAGE_CHARS + 50);
    expect(describeHttpError(400, errorBody("bad_request", long))).toHaveLength(MAX_MESSAGE_CHARS);
  });

  it("falls back to fixed text for a body that is not the error shape", () => {
    expect(describeHttpError(429, "Too Many")).toBe(
      "Too many requests. Wait a moment and try again.",
    );
    expect(describeHttpError(502, '{"detail": "x"}')).toBe(
      "The API answered with an error (HTTP 502).",
    );
    expect(describeHttpError(500, errorBody("internal_error", "   "))).toBe(
      "The API answered with an error (HTTP 500).",
    );
  });

  it("uses the 429 message from the API when it sends one", () => {
    const body = errorBody("rate_limited", "Too many requests. Wait 30 seconds and try again.");
    expect(describeHttpError(429, body)).toBe("Too many requests. Wait 30 seconds and try again.");
  });
});

describe("createApiClient", () => {
  it("lists results and checks the list", async () => {
    const fetchMock = fakeFetch('{"case_ids": ["a1", "b-2"], "mock_data": true}');
    await expect(createApiClient(fetchMock).listResults()).resolves.toEqual({
      case_ids: ["a1", "b-2"],
      mock_data: true,
    });
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/results");
  });

  it.each([
    '{"case_ids": ["../etc"], "mock_data": true}',
    '{"case_ids": "a1", "mock_data": true}',
    '{"case_ids": [], "mock_data": true, "extra": 1}',
    "[]",
  ])("refuses a list in the wrong shape: %s", async (body) => {
    const error = await createApiClient(fakeFetch(body))
      .listResults()
      .catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).message).toMatch(/^The case list from the API is not valid/);
  });

  it("loads one result by its encoded id", async () => {
    const fetchMock = fakeFetch('{"case_id": "T1-INC-DEV-01"}');
    await expect(createApiClient(fetchMock).loadResult("T1-INC-DEV-01")).resolves.toEqual({
      case_id: "T1-INC-DEV-01",
    });
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/results/T1-INC-DEV-01");
  });

  it.each(["..", "../secret", "a/b", "", "-x", "a".repeat(65), "a%2F"])(
    "never requests a bad id: %s",
    async (caseId) => {
      const fetchMock = fakeFetch("{}");
      await expect(createApiClient(fetchMock).loadResult(caseId)).rejects.toBeInstanceOf(ApiError);
      expect(fetchMock).not.toHaveBeenCalled();
    },
  );

  it("passes on an unexpected error from a reader", async () => {
    const fetchMock = vi.fn<typeof fetch>(() =>
      Promise.resolve({
        ok: true,
        status: 200,
        text: () => Promise.reject(new RangeError("odd")),
      } as unknown as Response),
    );
    await expect(createApiClient(fetchMock).listResults()).rejects.toBeInstanceOf(RangeError);
  });
});

describe("isCaseId", () => {
  it("matches the server's id pattern", () => {
    expect(isCaseId("T1-INC-DEV-01")).toBe(true);
    expect(isCaseId("a_b")).toBe(true);
    expect(isCaseId("_a")).toBe(false);
    expect(isCaseId("a b")).toBe(false);
  });
});
