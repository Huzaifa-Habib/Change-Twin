/** Test-only helper: read a repository file by its path relative to the repository root. */
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/** The repository root (this file is `web/src/test/repoFiles.ts`). */
export const REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");

/** Read a UTF-8 text file, e.g. `repoText("docs/schemas/result.schema.json")`. */
export function repoText(relative: string): string {
  return readFileSync(resolve(REPO_ROOT, relative), "utf8");
}
