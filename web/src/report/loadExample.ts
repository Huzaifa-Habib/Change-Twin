/**
 * Loading the bundled example `result.json`.
 *
 * `public/examples/result.json` is a byte-for-byte copy of `docs/schemas/examples/result.json`
 * (checked by `loadExample.test.ts`). It is an example of the format, not the output of a real run.
 */

/** Largest result file the page accepts, in characters (the example is about 6 KB). */
export const MAX_RESULT_CHARS = 5_000_000;

/** Thrown when the file cannot be fetched or is too large. The message is safe to show. */
export class LoadError extends Error {
  override readonly name = "LoadError";
}

/** URL of the bundled example, relative to the app's base path. */
export function exampleUrl(base: string = import.meta.env.BASE_URL): string {
  return `${base}examples/result.json`;
}

/**
 * Fetch a result file and parse it as JSON. The value is still untrusted: pass it to
 * `parseResult` before use.
 *
 * @param url - Where to fetch the file from (same origin).
 * @returns The parsed JSON value.
 * @throws LoadError if the request fails or the file is too large.
 * @throws SyntaxError if the file is not valid JSON.
 */
export async function fetchResultJson(url: string = exampleUrl()): Promise<unknown> {
  const response = await fetch(url, { headers: { Accept: "application/json" } });
  if (!response.ok) {
    throw new LoadError(`The result file could not be loaded (HTTP ${String(response.status)}).`);
  }
  const text = await response.text();
  if (text.length > MAX_RESULT_CHARS) {
    throw new LoadError("The result file is too large to show.");
  }
  return JSON.parse(text) as unknown;
}
