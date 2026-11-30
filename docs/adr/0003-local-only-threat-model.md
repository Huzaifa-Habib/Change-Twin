# ADR 0003: Treat ChangeTwin as a local-only, single-user tool for threat modelling

- **Status:** Accepted
- **Date:** 2026-11-30

## Context
ChangeTwin checks proposed Cisco IOS changes against Batfish on the user's own machine. The approved scope
excludes real or live devices, automatic deployment, user accounts and cloud hosting. The v1.0 release is
`docker compose up` on a clean machine, with the web app at `http://127.0.0.1:5173`.

The security controls we build depend on who can reach the tool and what they can send it. A multi-user,
network-facing service would need authentication, authorisation, rate limiting, TLS and audit logs. A local,
single-user tool does not, but it still reads files the user did not write: config files, zips, YAML and JSON
copied from elsewhere. Those files could be malformed or deliberately hostile.

This was decision D4 in `docs/phases/PHASE-0.md`, approved by the user on 30 Nov 2026.

## Decision
We will model ChangeTwin as a **local-only, single-user tool**:
- Every service listens on `127.0.0.1` only. Nothing is exposed to the network.
- There are no user accounts, no authentication and no secrets.
- The user is trusted. **The input files are not.** The main risk is untrusted input: uploaded configs, zips,
  YAML, JSON and path parameters.
- The controls in the "Security rules" section of `CLAUDE.md` are the required controls. `docs/threat_model.md`
  lists each one with the threat it addresses and the phase that implements it.

## Consequences
- We spend effort on input validation, safe extraction, container hardening and supply-chain checks, not on
  authentication or multi-tenant isolation.
- Hosting ChangeTwin on a shared server or the internet is out of scope. Doing so would need a new ADR and a
  new threat model (authentication, TLS, rate limiting, audit logging).
- Another process or user on the same machine can reach the `127.0.0.1` ports. We accept this as a residual
  risk for a single-user lab tool.
- `docs/threat_model.md` must stay in step with `CLAUDE.md`. A new security rule means a new row there.
