import { afterEach, describe, expect, it, vi } from "vitest";

import { repoText } from "../test/repoFiles";
import { exampleUrl, fetchResultJson, LoadError, MAX_RESULT_CHARS } from "./loadExample";

function stubFetch(body: string, status = 200): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn(() => Promise.resolve(new Response(body, { status })));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("bundled example", () => {
  it("is a byte-for-byte copy of docs/schemas/examples/result.json", () => {
    expect(repoText("web/public/examples/result.json")).toBe(
      repoText("docs/schemas/examples/result.json"),
    );
  });

  it("is served under the app's base path", () => {
    expect(exampleUrl("/")).toBe("/examples/result.json");
    expect(exampleUrl("/app/")).toBe("/app/examples/result.json");
    expect(exampleUrl()).toBe(`${import.meta.env.BASE_URL}examples/result.json`);
  });
});

describe("fetchResultJson", () => {
  it("fetches and parses the file", async () => {
    const fetchMock = stubFetch('{"case_id": "x"}');
    await expect(fetchResultJson("/examples/result.json")).resolves.toEqual({ case_id: "x" });
    expect(fetchMock).toHaveBeenCalledWith("/examples/result.json", {
      headers: { Accept: "application/json" },
    });
  });

  it("raises LoadError on an HTTP error", async () => {
    stubFetch("missing", 404);
    await expect(fetchResultJson()).rejects.toEqual(
      new LoadError("The result file could not be loaded (HTTP 404)."),
    );
  });

  it("raises LoadError on a file that is too large", async () => {
    stubFetch(" ".repeat(MAX_RESULT_CHARS + 1));
    await expect(fetchResultJson()).rejects.toBeInstanceOf(LoadError);
  });

  it("raises SyntaxError on text that is not JSON", async () => {
    stubFetch("<html>not json</html>");
    await expect(fetchResultJson()).rejects.toBeInstanceOf(SyntaxError);
  });
});
