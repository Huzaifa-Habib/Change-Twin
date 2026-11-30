# Security policy

## What ChangeTwin is

ChangeTwin is a single-user tool that runs **only on the user's own machine** (ADR 0003). It checks proposed
changes to fictional lab networks of Cisco IOS devices. It never connects to real devices, never deploys a change, has no user
accounts and needs no secrets. Every service listens on `127.0.0.1` only. It is a student final-year project
(SSUET FYDP group CNS-14), not a supported product.

The main risk is **untrusted input**: config files, zips, YAML and JSON that the user opens. The threat model and
the list of controls are in [`docs/threat_model.md`](docs/threat_model.md).

## Supported versions

| Version | Supported |
|---|---|
| `main` branch (pre-release, `0.x`) | yes, until `v1.0` is released |
| `v1.0` (when released) | yes, for the rest of the project |
| anything older | no |

## Reporting a vulnerability

Please report security problems **privately**. Do not open a public issue or pull request for them.

1. Use GitHub's private vulnerability reporting: the repository's **Security** tab, then **Report a
   vulnerability**. If that option is not shown, contact the team lead (Huzaifa, GitHub `Huzaifa-Habib`)
   directly and ask for a private channel. Do not put the details in a public place.
2. Include what you found, the steps or file that reproduces it, the commit you tested, and the impact you expect.
   Never include real passwords, keys or community strings. Use fake values.
3. We aim to reply within 7 days. This is a student team working during term time, so fixes are made on a
   best-effort basis.

In scope: anything that lets a hostile input file or request read or write outside the working folders, run code,
exhaust disk or memory, make a risky change get PASS, or leak secrets from configs into evidence or report copies.
Also in scope: supply-chain problems in our dependencies, images and GitHub Actions.

Out of scope (see the threat model, section 6): network attackers (the tool is not exposed beyond `127.0.0.1`),
other users or processes on the same machine, a compromised operating system, Docker engine or browser, and bugs
inside Batfish itself (report those to the Batfish project).

## If a secret is committed

ChangeTwin needs no secrets, so a committed secret is always a mistake. Follow
[`CONTRIBUTING.md`](CONTRIBUTING.md), "If a secret is committed": rotate it first, then tell the team lead.
