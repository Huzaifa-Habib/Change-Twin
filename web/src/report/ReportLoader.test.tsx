import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { describe, expect, it, vi } from "vitest";

import { AXE_TEST_TIMEOUT_MS } from "../test/axe";
import { LoadError } from "./loadExample";
import { describeLoadFailure, ReportLoader } from "./ReportLoader";
import { exampleResult } from "./testFixtures";

function rejectWith(error: unknown): () => Promise<unknown> {
  return () => Promise.reject(error instanceof Error ? error : new Error("not an Error"));
}

describe("ReportLoader", () => {
  it("shows a loading notice, then the report", async () => {
    const example = exampleResult();
    render(<ReportLoader load={() => Promise.resolve(example)} />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading the report...");
    expect(
      await screen.findByRole("heading", { name: "Report for case T1-INC-DEV-01" }),
    ).toBeInTheDocument();
  });

  it("shows the error state for a file that is not valid JSON", async () => {
    const load = () => Promise.resolve(JSON.parse("{not json") as unknown);
    render(<ReportLoader load={load} />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The report cannot be shown");
    expect(alert).toHaveTextContent("The result file is not valid JSON.");
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
  });

  it("shows the error state and the first problem for JSON in the wrong shape", async () => {
    render(<ReportLoader load={() => Promise.resolve({ case_id: "<b>x</b>" })} />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("does not match the result format (ADR 0004)");
    expect(alert).toHaveTextContent("First problem: result.case_id: has an invalid format");
    expect(alert.querySelector("b")).toBeNull();
  });

  it("shows a load error message and can try again", async () => {
    const user = userEvent.setup();
    const example = exampleResult();
    const load = vi
      .fn<() => Promise<unknown>>()
      .mockRejectedValueOnce(new LoadError("The result file could not be loaded (HTTP 500)."))
      .mockResolvedValueOnce(example);
    render(<ReportLoader load={load} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("(HTTP 500)");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: /^Report for case/ })).toBeInTheDocument();
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("never shows the text of an unexpected error", async () => {
    render(<ReportLoader load={rejectWith(new TypeError("secret stack detail"))} />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The result file could not be loaded.");
    expect(alert).not.toHaveTextContent("secret stack detail");
  });

  it("has no axe violations in the error state", { timeout: AXE_TEST_TIMEOUT_MS }, async () => {
    const { container } = render(<ReportLoader load={() => Promise.resolve(null)} />);
    await screen.findByRole("alert");
    const results = await axe.run(container);
    expect(results.violations.map((violation) => violation.id)).toEqual([]);
  });

  it("ignores a load that finishes after unmounting", async () => {
    let finish: (value: unknown) => void = () => undefined;
    const pending = new Promise<unknown>((resolve) => {
      finish = resolve;
    });
    const { unmount } = render(<ReportLoader load={() => pending} />);
    unmount();
    finish(exampleResult());
    await expect(pending).resolves.toBeDefined();
  });
});

describe("describeLoadFailure", () => {
  it("gives a safe message for each kind of failure", () => {
    expect(describeLoadFailure(new SyntaxError("Unexpected token"))).toBe(
      "The result file is not valid JSON.",
    );
    expect(describeLoadFailure(new LoadError("Too large."))).toBe("Too large.");
    expect(describeLoadFailure("odd")).toBe("The result file could not be loaded.");
  });
});
