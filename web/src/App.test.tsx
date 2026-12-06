import { render, screen } from "@testing-library/react";
import axe from "axe-core";
import { describe, expect, it } from "vitest";

import { App } from "./App";
import type { ApiClient } from "./api/client";
import { AXE_TEST_TIMEOUT_MS } from "./test/axe";
import { exampleResult } from "./report/testFixtures";

const mockApi: ApiClient = {
  listResults: () => Promise.resolve({ case_ids: ["T1-INC-DEV-01"], mock_data: true }),
  loadResult: () => Promise.resolve(exampleResult() as unknown),
};

describe("App", () => {
  it("shows the ChangeTwin heading, the mock-data notice and the report from the API", async () => {
    render(<App api={mockApi} />);
    expect(screen.getByRole("heading", { level: 1, name: "ChangeTwin" })).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { level: 2, name: "Report for case T1-INC-DEV-01" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveTextContent("Mock data (Phase 2)");
    expect(screen.getByRole("main")).toHaveTextContent("not the output of a real run");
  });

  it("has no axe accessibility violations", { timeout: AXE_TEST_TIMEOUT_MS }, async () => {
    const { container } = render(<App api={mockApi} />);
    await screen.findByRole("article");
    const results = await axe.run(container);
    expect(results.violations.map((violation) => violation.id)).toEqual([]);
  });
});
