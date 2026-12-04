/**
 * Per-test timeout for the tests that run axe-core.
 *
 * Vitest's default is 5000 ms. On 3 Dec 2026 "has no axe violations for the example" ran past it once during
 * `nox -s verify` while other jobs loaded the machine (it was stopped at 5027 ms); a re-run passed. The assertions
 * were fine: axe itself was slow.
 *
 * Measured on 4 Dec 2026: the four axe test files run 10 times while other agents ran nox in parallel. Slowest axe
 * test per run, over the 10 runs: App 3223 ms, Report example 1893 ms, Report PASS/FAIL/hostile 1482 ms,
 * ReportLoader error state 536 ms. 30 s is about nine times the slowest measured run and six times the observed
 * failure point, so a loaded machine has clear headroom while a real hang still fails the test.
 *
 * This only gives axe time to finish. It does not change what is checked: every axe test still asserts zero
 * violations with axe's default rules.
 */
export const AXE_TEST_TIMEOUT_MS = 30_000;
