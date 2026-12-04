import { describe, expect, it } from "vitest";

import { AXE_TEST_TIMEOUT_MS } from "./axe";

/** Every component test file, as source text, so the guard below sees new axe tests too. */
const TEST_SOURCES: Record<string, string> = import.meta.glob<string>("../**/*.test.tsx", {
  query: "?raw",
  import: "default",
  eager: true,
});

/** Titles of tests whose name mentions axe, and how many of them set the shared timeout. */
function axeTests(source: string): { titles: string[]; withTimeout: number } {
  const titles = [...source.matchAll(/\bit\(\s*"([^"]*axe[^"]*)"/g)].map((match) => match[1] ?? "");
  const withTimeout = [
    ...source.matchAll(/\bit\(\s*"[^"]*axe[^"]*",\s*\{\s*timeout:\s*AXE_TEST_TIMEOUT_MS\s*\}/g),
  ].length;
  return { titles, withTimeout };
}

describe("axe test timeout", () => {
  it("gives axe clear headroom over Vitest's 5000 ms default", () => {
    expect(AXE_TEST_TIMEOUT_MS).toBeGreaterThanOrEqual(6 * 5000);
  });

  it("is set on every test that runs axe", () => {
    const perFile = Object.entries(TEST_SOURCES)
      .filter(([, source]) => source.includes('from "axe-core"'))
      .map(([file, source]) => ({ file, ...axeTests(source) }));
    // The four axe tests in App, Report (two) and ReportLoader; a new one must be counted here too.
    expect(perFile.reduce((total, entry) => total + entry.titles.length, 0)).toBeGreaterThanOrEqual(
      4,
    );
    for (const entry of perFile) {
      expect(entry.titles.length, `${entry.file} has no test named for axe`).toBeGreaterThan(0);
      expect(entry.withTimeout, `${entry.file}: ${entry.titles.join(", ")}`).toBe(
        entry.titles.length,
      );
    }
  });
});
