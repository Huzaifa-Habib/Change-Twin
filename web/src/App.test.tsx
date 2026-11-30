import { render, screen } from "@testing-library/react";
import axe from "axe-core";
import { describe, expect, it } from "vitest";

import { App } from "./App";

describe("App", () => {
  it("shows the ChangeTwin heading and the Phase 2 notice", () => {
    render(<App />);
    expect(screen.getByRole("heading", { level: 1, name: "ChangeTwin" })).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveTextContent("The web app arrives in Phase 2.");
  });

  it("has no axe accessibility violations", async () => {
    const { container } = render(<App />);
    const results = await axe.run(container);
    expect(results.violations.map((violation) => violation.id)).toEqual([]);
  });
});
