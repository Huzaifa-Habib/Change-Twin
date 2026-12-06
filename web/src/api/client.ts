/**
 * Typed client for the ChangeTwin read-only API (`api/`, Phase 2 task 7).
 *
 * Every response is untrusted: the list is checked with the readers in `report/reader.ts`, and a
 * result is returned as parsed JSON for `parseResult` to check. Error messages shown to the user
 * are either fixed text here or the API's own `error.message`, shortened and rendered as plain
 * text. No stack trace or raw exception text is ever shown.
 *
 * The app calls the API on its own origin under `/api` (the Vite dev server and, in Phase 3,
 * nginx forward `/api` to the API on 127.0.0.1:8000), so the strict CSP `default-src 'self'`
 * still allows the calls.
 */
import { LoadError, MAX_RESULT_CHARS } from "../report/loadExample";
import {
  arrayOf,
  boolean,
  InvalidResultError,
  objectOf,
  string,
  type Reader,
} from "../report/reader";

/** The case id pattern of `changetwin/schema.py` (`ID_PATTERN`). */
export const CASE_ID_PATTERN = "^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$";

/** Where the API is mounted, relative to the app's origin. */
export const API_BASE = "/api";

/** Time limit for one API call, in milliseconds. The API itself stops a request at 10 s. */
export const API_TIMEOUT_MS = 15_000;

/** Longest API error message shown, in characters. */
export const MAX_MESSAGE_CHARS = 300;

/** Most case ids accepted in a list (the API lists at most 1000 by default). */
export const MAX_LISTED_CASES = 1000;

/** Body of `GET /api/results`. */
export interface ResultList {
  readonly case_ids: readonly string[];
  readonly mock_data: boolean;
}

const resultListReader: Reader<ResultList> = objectOf<ResultList>("ResultList", {
  case_ids: arrayOf(string({ pattern: CASE_ID_PATTERN }), { maxItems: MAX_LISTED_CASES }),
  mock_data: boolean,
});

interface ErrorBody {
  readonly code: string;
  readonly message: string;
}

const errorReader: Reader<{ readonly error: ErrorBody }> = objectOf("ErrorResponse", {
  error: objectOf<ErrorBody>("ErrorBody", {
    code: string({ maxLength: 64 }),
    message: string({ maxLength: 2000 }),
  }),
});

/**
 * Thrown when an API call fails. The message is safe to show as plain text. It extends `LoadError`
 * (and keeps its `name`), so `describeLoadFailure` shows the message.
 */
export class ApiError extends LoadError {
  constructor(
    message: string,
    /** HTTP status, or `null` when no answer arrived. */
    readonly status: number | null,
  ) {
    super(message);
  }
}

/** The operations the web app needs; tests pass a fake one. */
export interface ApiClient {
  /** List the case ids that have a stored result. */
  readonly listResults: () => Promise<ResultList>;
  /** Fetch one stored result as parsed, still untrusted JSON. */
  readonly loadResult: (caseId: string) => Promise<unknown>;
}

/** Tell whether a case id matches the id pattern. */
export function isCaseId(value: string): boolean {
  return new RegExp(CASE_ID_PATTERN).test(value);
}

/** Pick a safe message for a failed HTTP response from its status and (untrusted) body. */
export function describeHttpError(status: number, bodyText: string): string {
  try {
    const parsed = errorReader.read(JSON.parse(bodyText) as unknown, "error");
    const message = parsed.error.message.trim();
    if (message !== "") return message.slice(0, MAX_MESSAGE_CHARS);
  } catch (error: unknown) {
    if (!(error instanceof SyntaxError || error instanceof InvalidResultError)) throw error;
  }
  if (status === 429) return "Too many requests. Wait a moment and try again.";
  return `The API answered with an error (HTTP ${String(status)}).`;
}

function isAbort(error: unknown): boolean {
  return (
    error instanceof DOMException && (error.name === "AbortError" || error.name === "TimeoutError")
  );
}

/**
 * GET a JSON document from the API.
 *
 * @param path - Path below `API_BASE`, already encoded.
 * @param fetchImpl - The fetch function (tests pass a fake one).
 * @returns The parsed JSON value, still untrusted.
 * @throws ApiError for a network failure, a timeout, an HTTP error or a body that is too large.
 * @throws SyntaxError if the body is not valid JSON.
 */
export async function getJson(path: string, fetchImpl: typeof fetch = fetch): Promise<unknown> {
  let response: Response;
  try {
    response = await fetchImpl(`${API_BASE}${path}`, {
      headers: { Accept: "application/json" },
      signal: AbortSignal.timeout(API_TIMEOUT_MS),
    });
  } catch (error: unknown) {
    if (isAbort(error)) throw new ApiError("The API did not answer in time. Try again.", null);
    throw new ApiError(
      "The ChangeTwin API cannot be reached. Check that it is running on 127.0.0.1:8000.",
      null,
    );
  }
  const text = await response.text();
  if (!response.ok) throw new ApiError(describeHttpError(response.status, text), response.status);
  if (text.length > MAX_RESULT_CHARS) {
    throw new ApiError("The API answer is too large to show.", response.status);
  }
  return JSON.parse(text) as unknown;
}

/** Build the client that talks to the real API. */
export function createApiClient(fetchImpl: typeof fetch = fetch): ApiClient {
  return {
    async listResults() {
      const value = await getJson("/results", fetchImpl);
      try {
        return resultListReader.read(value, "list");
      } catch (error: unknown) {
        if (error instanceof InvalidResultError) {
          throw new ApiError(`The case list from the API is not valid (${error.message}).`, 200);
        }
        throw error;
      }
    },
    async loadResult(caseId) {
      if (!isCaseId(caseId)) throw new ApiError("The case id is not valid.", null);
      return getJson(`/results/${encodeURIComponent(caseId)}`, fetchImpl);
    },
  };
}
