# ADR 0005: Stay on ESLint 9 for the web lint

- **Status:** Accepted
- **Date:** 2026-11-30

## Context
`web/` uses ESLint with typescript-eslint, react-hooks and jsx-a11y, as CLAUDE.md requires. The pinned
`eslint-plugin-jsx-a11y` 6.10.2 is still the latest release. It declares the peer range
`eslint: ^3 || ^4 || ^5 || ^6 || ^7 || ^8 || ^9` (`npm view eslint-plugin-jsx-a11y@6.10.2 peerDependencies`,
checked 1 Dec 2026), so it does not support ESLint 10. ESLint 9 is end-of-life. On npm, `latest` is 10.16.0
and 9.39.5 carries the `maintenance` tag. `web/package.json` pins `eslint` and `@eslint/js` at 9.39.5.

We considered three options:
1. Stay on ESLint 9 with the official jsx-a11y plugin.
2. Move to ESLint 10 now and drop jsx-a11y. That breaks the CLAUDE.md accessibility lint rule.
3. Move to ESLint 10 with the community fork `eslint-plugin-jsx-a11y-x` (0.2.0, peer range
   `eslint: ^9.0.0 || ^10.0.0`). The fork is young and has a different maintainer, so it is a supply-chain
   change that needs its own review.

## Decision
We will stay on ESLint 9 (9.39.5) with `eslint-plugin-jsx-a11y` 6.10.2. ESLint is a dev-only tool. It never
runs in the product and adds nothing to the built bundle. `npm audit --audit-level=high` is clean for `web/`.
We will revisit this decision in Phase 2, when the web work starts. We will move to ESLint 10 once jsx-a11y
supports it, or adopt `eslint-plugin-jsx-a11y-x` after reviewing it, and record the change in a new ADR.

## Consequences
- The accessibility lint stays in place, and the lint setup matches the CI run that is already green.
- We run a linter that no longer gets regular fixes. The risk is limited to developer machines and CI, and
  `npm audit` and Dependabot security updates still cover it.
- What we checked in `.github/dependabot.yml` (1 Dec 2026): the `npm` ecosystem for `/web` covers every package
  in `web/package.json`, including `eslint`, `@eslint/js` and `eslint-plugin-jsx-a11y`. There is no `ignore:`
  rule. The `npm-minor-patch` group takes only minor and patch updates, so major updates are not hidden in it. We
  added an `eslint-major` group for `eslint` and `@eslint/js` (major updates only), so that both move together
  in one visible PR.
- Known limit: Dependabot checks peer dependencies, so it may not open the ESLint 10 PR while jsx-a11y's peer
  range excludes 10. A new jsx-a11y release would still come through the normal update PRs. The Phase 2
  revisit is the backstop that keeps this from being forgotten.
