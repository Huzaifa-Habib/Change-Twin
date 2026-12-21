# cases/pilot

The 20 pilot cases, Phase 3 (task 2, decision D1). A member reads the trace of each one. See `cases/README.md`
for the case folder layout.

**Status: drafts.** Every `expected` was drafted before any run and is not confirmed
(`expected_confirmed_by: null`). No pilot case may run until a member confirms it (see `LOG.md`).

**How each case is built.** `old/` is the lab network (`networks/T1`, `T2` or `T3`) byte for byte, and so are
`inventory_old.json`, `inventory_new.json` and `rules.yaml`. `new/` is the network plus only the change the
category needs. An incomplete-input case still lists the missing device and link in `inventory_new.json`,
because the engineer knows they exist (PROJECT_SPEC section 4). The exact edits are declared in
`tests/unit/test_pilot_cases.py`, which checks that the folders hold exactly them.

**Mix (D1).** 5 ACL violations, 5 route violations, 2 each of missing device, missing link and unsupported
command, 3 safe cases and 1 safe case with an unrelated warning; T1 6, T2 7, T3 7.

**Ids.** D1 writes the ids with a `P` number (`T2-RTE-P01`). The schema's case-id pattern does not accept that
yet, so the folders and `case.yaml` use the interim id `Tn-<code>-9k` for `Pk` until Phase 3 task 3 widens it.
The Phase 4 generator numbers at most 15 cases per category and network, so 91 to 99 stay free for the pilot.

| Case id | Change in the new snapshot | Target rule | Expected | Why (drafted) |
|---|---|---|---|---|
| T1-ACL-91 | edge `PRINTER_IN`: `5 permit ip 10.1.30.0 0.0.0.255 10.1.20.0 0.0.0.255` above the R5 deny | R5 DENY | `FAIL` | printer traffic to staff is now permitted |
| T1-ACL-92 | edge `GUEST_IN`: `15 deny tcp 10.1.10.0 0.0.0.255 any eq www` above the www permit | R2 ALLOW | `FAIL` | guest http to the internet is dropped |
| T1-RTE-91 | core: `ip route 10.1.201.0 255.255.255.0 10.1.255.6` removed | R3 ALLOW | `FAIL` | core sends dns traffic to edge by default, and edge sends it back |
| T1-RTE-92 | core: route to dc's loopback 10.1.250.3 points at acc (10.1.255.10) | R6 ALLOW | `FAIL` | acc sends it back to core, so dc's loopback is not reached |
| T1-INC-LNK-91 | edge `PRINTER_IN`: line 10 (the R5 deny) removed; core `GigabitEthernet0/2` (to acc) removed | R5 DENY | `UNKNOWN` | C2: the core–acc link on R5's path is missing |
| T1-SAFE-91 | edge `GUEST_IN`: `40 permit icmp 10.1.10.0 0.0.0.255 any echo` after the deny | R1 DENY | `PASS` | the deny of internal subnets still matches first |
| T2-ACL-91 | dc: new ACL `PAYROLL_OUT` outbound on the payroll interface (https to the server only from mgmt) | R4 ALLOW | `FAIL` | staff https to the payroll server is denied |
| T2-ACL-92 | floor1 `PRINTER_IN` line 10: destination `10.2.21.0` instead of `10.2.20.0` | R5 DENY | `FAIL` | line 20 now permits printer traffic to staff |
| T2-RTE-91 | floor2: `ip route 10.2.201.0 255.255.255.0 Null0` added (redesigned 22 Dec, issue #114) | R3 ALLOW | `FAIL` | floor2 drops staff traffic to dns (null route) inside the lab |
| T2-INC-DEV-91 | floor1 `PRINTER_IN`: printer-to-staff permit above the deny; `floor2.cfg` left out | R5 DENY | `UNKNOWN` | C1: floor2, the destination device, has no file |
| T2-INC-CMD-91 | floor1 `GUEST_IN`: guest-to-payroll https permit with `match-any +syn +ack` (candidate a05) | R1 DENY | `UNKNOWN` | C3: Batfish flags the line inside `GUEST_IN` |
| T2-SAFE-91 | floor2 `GigabitEthernet0/0`: `ip ospf cost 50` | R4 ALLOW | `PASS` | staff traffic still reaches payroll through core2 |
| T2-SAFE-UW-91 | floor1 `GUEST_IN`: icmp echo permit after the deny; `PRINTER_IN`: `15 permit tcp ... eq 443 precedence 5` (candidate a09's clause) | R1 DENY | `PASS` | C4: the flagged line is in `PRINTER_IN`, outside R1's dependency set |
| T3-ACL-91 | br-acc `GUEST_IN` line 30: port 8443 instead of 443 | R2 ALLOW | `FAIL` | guest https to the internet is dropped |
| T3-RTE-91 | wan-br: `ip route 0.0.0.0 0.0.0.0 10.3.255.17` removed | R4 ALLOW | `FAIL` | the branch has no route to the head office |
| T3-RTE-92 | wan-br: `ip route 10.3.250.8 255.255.255.255 10.3.255.17` added (redesigned 22 Dec, issue #114) | R6 ALLOW | `FAIL` | wan-br sends br-acc's loopback back to wan-hq, so mgmt traffic loops between them |
| T3-INC-DEV-91 | hq-dc OSPF: `network 10.3.200.0 0.0.0.255 area 0` removed; `hq-core.cfg` left out | R4 ALLOW | `UNKNOWN` | C1: hq-core, on R4's path, has no file |
| T3-INC-LNK-91 | hq-core OSPF: `passive-interface GigabitEthernet0/1`; wan-br `GigabitEthernet0/0` (to br-core) removed | R3 ALLOW | `UNKNOWN` | C2: the wan-br–br-core link on R3's path is missing |
| T3-INC-CMD-91 | br-acc `GUEST_IN`: guest-to-payroll https permit with `match-all +syn -ack` (candidate a06) | R1 DENY | `UNKNOWN` | C3: Batfish flags the line inside `GUEST_IN` |
| T3-SAFE-91 | br-acc `PRINTER_IN`: `15 deny ip 10.3.30.0 0.0.0.255 10.3.99.0 0.0.0.255` | R5 DENY | `PASS` | the change only narrows printer traffic |

**Unsupported commands.** a05 and a06 are experiment 1 candidates (`docs/batfish_notes.md`, Cisco reference
*permit (IP)*, TCP form) that Batfish marked `UNRECOGNIZED` on their own line, and the R1 packet (a TCP SYN)
matches them as IOS defines them. a09's clause (`precedence 5`) is also `UNRECOGNIZED` there. The pilot uses
them with T2 and T3 addresses; Batfish has not yet been asked about these exact lines, because no pilot case
runs before its expected verdict is confirmed. The pilot run (task 12) shows the parse warnings.

**Tests.** `tests/unit/test_pilot_cases.py` (no Batfish): the D1 counts, ids, drafts, folder contents, every
folder loaded through `load_case_folder`, the declared edits, and where each edit lands in the target rule's
dependency set (M1, `changetwin/dependency.py`).
