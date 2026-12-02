import { useCallback, useEffect, useState } from "react";

import { LoadError } from "./loadExample";
import { Report } from "./Report";
import { parseResult, type Result } from "./result";

type LoadState =
  | { readonly status: "loading" }
  | { readonly status: "ready"; readonly result: Result }
  | { readonly status: "error"; readonly message: string; readonly detail: string | null };

/**
 * Turn a load or parse failure into a message that is safe to show. No stack trace is shown.
 */
export function describeLoadFailure(error: unknown): string {
  if (error instanceof SyntaxError) return "The result file is not valid JSON.";
  if (error instanceof LoadError) return error.message;
  return "The result file could not be loaded.";
}

async function loadState(load: () => Promise<unknown>): Promise<LoadState> {
  try {
    const outcome = parseResult(await load());
    if (outcome.ok) return { status: "ready", result: outcome.result };
    return {
      status: "error",
      message: "The result file does not match the result format (ADR 0004).",
      detail: outcome.problem,
    };
  } catch (error: unknown) {
    return { status: "error", message: describeLoadFailure(error), detail: null };
  }
}

interface ReportLoaderProps {
  /** Returns the parsed, still untrusted JSON of a result file. */
  readonly load: () => Promise<unknown>;
}

/** Load a result, check it, and show the report, a loading notice or an error state. */
export function ReportLoader({ load }: ReportLoaderProps) {
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    void loadState(load).then((next) => {
      if (active) setState(next);
    });
    return () => {
      active = false;
    };
  }, [load, attempt]);

  const retry = useCallback(() => {
    setState({ status: "loading" });
    setAttempt((count) => count + 1);
  }, []);

  if (state.status === "loading") {
    return (
      <p role="status" className="muted">
        Loading the report...
      </p>
    );
  }
  if (state.status === "error") {
    return (
      <div role="alert" className="load-error">
        <h2>The report cannot be shown</h2>
        <p>{state.message}</p>
        {state.detail !== null && (
          <p>
            <span className="label">First problem:</span> <code>{state.detail}</code>
          </p>
        )}
        <button type="button" onClick={retry}>
          Try again
        </button>
      </div>
    );
  }
  return <Report result={state.result} />;
}
