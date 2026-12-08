import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { describe, expect, it, vi } from "vitest";

import { ApiError, type ApiClient, type ResultList } from "./api/client";
import { ResultBrowser } from "./ResultBrowser";
import { exampleResult } from "./report/testFixtures";
import { AXE_TEST_TIMEOUT_MS } from "./test/axe";

function resultFor(caseId: string): unknown {
  return { ...exampleResult(), case_id: caseId };
}

function fakeApi(list: ResultList, overrides: Partial<ApiClient> = {}): ApiClient {
  return {
    listResults: vi.fn(() => Promise.resolve(list)),
    loadResult: vi.fn((caseId: string) => Promise.resolve(resultFor(caseId))),
    ...overrides,
  };
}

describe("ResultBrowser", () => {
  it("shows a loading notice, then the first case's report", async () => {
    const api = fakeApi({ case_ids: ["case-a", "case-b"], mock_data: false });
    render(<ResultBrowser api={api} />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading the list of results...");
    expect(await screen.findByRole("heading", { name: "Report for case case-a" })).toBeVisible();
    expect(api.loadResult).toHaveBeenCalledWith("case-a");
    expect(screen.queryByText(/Mock data/)).not.toBeInTheDocument();
  });

  it("loads another case when the user chooses it", async () => {
    const user = userEvent.setup();
    const api = fakeApi({ case_ids: ["case-a", "case-b"], mock_data: true });
    render(<ResultBrowser api={api} />);
    await screen.findByRole("heading", { name: "Report for case case-a" });
    expect(screen.getByText(/Mock data \(Phase 2\)/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Case"), "case-b");
    expect(await screen.findByRole("heading", { name: "Report for case case-b" })).toBeVisible();
    expect(api.loadResult).toHaveBeenLastCalledWith("case-b");
  });

  it("says so when there are no stored results", async () => {
    render(<ResultBrowser api={fakeApi({ case_ids: [], mock_data: false })} />);
    expect(await screen.findByText(/No stored results yet/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Case")).not.toBeInTheDocument();
  });

  it("shows the API's message when the list fails, and can try again", async () => {
    const user = userEvent.setup();
    const listResults = vi
      .fn<ApiClient["listResults"]>()
      .mockRejectedValueOnce(new ApiError("Too many requests. Wait 30 seconds and try again.", 429))
      .mockResolvedValueOnce({ case_ids: ["case-a"], mock_data: false });
    render(<ResultBrowser api={fakeApi({ case_ids: [], mock_data: false }, { listResults })} />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The list of results cannot be shown");
    expect(alert).toHaveTextContent("Wait 30 seconds");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Report for case case-a" })).toBeVisible();
    expect(listResults).toHaveBeenCalledTimes(2);
  });

  it("never shows the text of an unexpected error", async () => {
    const listResults = () => Promise.reject(new TypeError("secret stack detail"));
    render(<ResultBrowser api={fakeApi({ case_ids: [], mock_data: false }, { listResults })} />);
    const alert = await screen.findByRole("alert");
    expect(alert).not.toHaveTextContent("secret stack detail");
  });

  it("renders a hostile API message as plain text", async () => {
    const listResults = () => Promise.reject(new ApiError("<img src=x onerror=alert(1)>", 500));
    render(<ResultBrowser api={fakeApi({ case_ids: [], mock_data: false }, { listResults })} />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("<img src=x onerror=alert(1)>");
    expect(alert.querySelector("img")).toBeNull();
  });

  it("shows the report's error state when one result fails to load", async () => {
    const loadResult = () => Promise.reject(new ApiError("No stored result for case case-a.", 404));
    render(
      <ResultBrowser api={fakeApi({ case_ids: ["case-a"], mock_data: false }, { loadResult })} />,
    );
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The report cannot be shown");
    expect(alert).toHaveTextContent("No stored result for case case-a.");
  });

  it("ignores a list that arrives after unmounting", async () => {
    let finish: (value: ResultList) => void = () => undefined;
    const pending = new Promise<ResultList>((resolve) => {
      finish = resolve;
    });
    const { unmount } = render(
      <ResultBrowser
        api={fakeApi({ case_ids: [], mock_data: false }, { listResults: () => pending })}
      />,
    );
    unmount();
    finish({ case_ids: [], mock_data: false });
    await expect(pending).resolves.toBeDefined();
  });

  it(
    "has no axe violations with a report and the case picker",
    { timeout: AXE_TEST_TIMEOUT_MS },
    async () => {
      const { container } = render(
        <ResultBrowser api={fakeApi({ case_ids: ["case-a", "case-b"], mock_data: true })} />,
      );
      await screen.findByRole("article");
      const results = await axe.run(container);
      expect(results.violations.map((violation) => violation.id)).toEqual([]);
    },
  );

  it(
    "has no axe violations in the list error state",
    { timeout: AXE_TEST_TIMEOUT_MS },
    async () => {
      const listResults = () =>
        Promise.reject(new ApiError("The API did not answer in time.", null));
      const { container } = render(
        <ResultBrowser api={fakeApi({ case_ids: [], mock_data: false }, { listResults })} />,
      );
      await screen.findByRole("alert");
      const results = await axe.run(container);
      expect(results.violations.map((violation) => violation.id)).toEqual([]);
    },
  );
});
