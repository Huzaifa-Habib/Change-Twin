# cases/pilot log

Dated record of confirmations of, and any later changes to, the expected verdicts of the 20 pilot cases.
A change to an expected verdict after a run must give the trace evidence that justifies it (CLAUDE.md,
"Verification and regression"). The expectation is never edited to match a run. Newest entry last.

## 21 Dec 2026: 20 pilot cases built, expected verdicts drafted (not confirmed)

- **Who:** `owais-m1` (agent for Owais, M1), Phase 3 task 2, decision D1. The configs are Owais's part; the
  `expected` values are drafts written from PROJECT_SPEC section 7 (the category fixes the target rule's
  verdict) and section 6 (the gate and the Batfish verdict), for Hasan's review (`hasan-m2-m3` next).
- **Before any run:** no pilot case has been given to Batfish or the pipeline.
- **Ids:** decision D1 names the ids with a `P` number. The schema's case-id pattern (`Tn-<code>-NN`) does not
  accept that yet, so each case uses the interim id `Tn-<code>-9k` for `Pk` until Phase 3 task 3 widens the
  pattern. Both are listed below.
- `expected` is the verdict of the target rule in the `changetwin` workflow. The other rules and the two
  baseline workflows are not drafted here.

🔔 **Human gate.** A member reads each draft (the change in `case.yaml`'s description and the diff of `old/`
and `new/`) and sets their own name in `expected_confirmed_by`, and in the last column here, before Phase 3
task 12 runs any pilot case. An agent never fills a name.

| Case id | D1 id | Folder | Category | Target rule | Expected | Confirmed by |
|---|---|---|---|---|---|---|
| T1-ACL-91 | T1-ACL-P01 | `T1-ACL-91/` | `acl_violation` | R5 | `FAIL` |  |
| T1-ACL-92 | T1-ACL-P02 | `T1-ACL-92/` | `acl_violation` | R2 | `FAIL` |  |
| T1-RTE-91 | T1-RTE-P01 | `T1-RTE-91/` | `route_violation` | R3 | `FAIL` |  |
| T1-RTE-92 | T1-RTE-P02 | `T1-RTE-92/` | `route_violation` | R6 | `FAIL` |  |
| T1-INC-LNK-91 | T1-INC-LNK-P01 | `T1-INC-LNK-91/` | `incomplete_link` | R5 | `UNKNOWN` |  |
| T1-SAFE-91 | T1-SAFE-P01 | `T1-SAFE-91/` | `safe` | R1 | `PASS` |  |
| T2-ACL-91 | T2-ACL-P01 | `T2-ACL-91/` | `acl_violation` | R4 | `FAIL` |  |
| T2-ACL-92 | T2-ACL-P02 | `T2-ACL-92/` | `acl_violation` | R5 | `FAIL` |  |
| T2-RTE-91 | T2-RTE-P01 | `T2-RTE-91/` | `route_violation` | R3 | `FAIL` |  |
| T2-INC-DEV-91 | T2-INC-DEV-P01 | `T2-INC-DEV-91/` | `incomplete_device` | R5 | `UNKNOWN` |  |
| T2-INC-CMD-91 | T2-INC-CMD-P01 | `T2-INC-CMD-91/` | `incomplete_command` | R1 | `UNKNOWN` |  |
| T2-SAFE-91 | T2-SAFE-P01 | `T2-SAFE-91/` | `safe` | R4 | `PASS` |  |
| T2-SAFE-UW-91 | T2-SAFE-UW-P01 | `T2-SAFE-UW-91/` | `safe_unrelated_warning` | R1 | `PASS` |  |
| T3-ACL-91 | T3-ACL-P01 | `T3-ACL-91/` | `acl_violation` | R2 | `FAIL` |  |
| T3-RTE-91 | T3-RTE-P01 | `T3-RTE-91/` | `route_violation` | R4 | `FAIL` |  |
| T3-RTE-92 | T3-RTE-P02 | `T3-RTE-92/` | `route_violation` | R6 | `FAIL` |  |
| T3-INC-DEV-91 | T3-INC-DEV-P01 | `T3-INC-DEV-91/` | `incomplete_device` | R4 | `UNKNOWN` |  |
| T3-INC-LNK-91 | T3-INC-LNK-P01 | `T3-INC-LNK-91/` | `incomplete_link` | R3 | `UNKNOWN` |  |
| T3-INC-CMD-91 | T3-INC-CMD-P01 | `T3-INC-CMD-91/` | `incomplete_command` | R1 | `UNKNOWN` |  |
| T3-SAFE-91 | T3-SAFE-P01 | `T3-SAFE-91/` | `safe` | R5 | `PASS` |  |

## 22 Dec 2026: Hasan's desk review of the 20 drafts, and drafts for the two baseline workflows (not confirmed)

- **Who:** `hasan-m2-m3` (agent for Hasan, M2/M3), Phase 3 task 2 (Hasan's part). Desk review only.
- **Before any run:** no pilot case was given to Batfish or the pipeline for this review. Every statement about
  what Batfish will do is a prediction from the recorded experiments in `docs/batfish_notes.md` (cited by
  number). None of it is Batfish output. Task 12 measures it.
- **What was read:** each case's `case.yaml`, the diff of `old/` and `new/`, both inventories and `rules.yaml`,
  against PROJECT_SPEC sections 3, 6 and 7, `changetwin/gate.py` (C1 to C4, checked in that order; once one
  fails the later ones are `skipped`) and `changetwin/verdict.py` ("ok" is any `SUCCESS` row for DENY and no
  `FAILURE` row for ALLOW; `SUCCESS` is `ACCEPTED`, `DELIVERED_TO_SUBNET` or `EXITS_NETWORK`).
- **Result:** all 20 drafted `expected` values agree with PROJECT_SPEC section 7 and with what the change really
  does to the target rule's traffic. **No `expected` value was changed.** Two route cases (T2-RTE-91 and
  T3-RTE-92) carry a high risk that the `changetwin` workflow will not give the expected FAIL (see "Risks").
- **Baseline drafts.** The `batfish_only` and `any_warning` columns say what each workflow is expected to answer
  for the target rule, as `cases/demo/LOG.md` did on 5 Dec 2026. They are drafts for a member to confirm. The
  `any_warning` column assumes that the lab networks raise no warning (measured for T1, T2 and T3 by
  `tests/integration/test_batfish_client.py`, `docs/batfish_notes.md`, 6 Dec 2026) and that only the
  incomplete-command and unrelated-warning cases add one.

🔔 **Human gate (unchanged).** These are drafts. A member reads each row, writes their own name in
`expected_confirmed_by` in `case.yaml` and in the "Confirmed by" column of the 21 Dec table above, and confirms
or corrects the two baseline columns here, before task 12 runs any case. An agent never fills a name.

| Case id | Target | `changetwin` (expected) | Review | `batfish_only` (draft) | `any_warning` (draft) |
|---|---|---|---|---|---|
| T1-ACL-91 | R5 DENY | `FAIL` | agree: `5 permit ip` printer to staff sits above `10 deny`, so printer to staff (edge, core, acc) is permitted in new only | `FAIL` | `FAIL` |
| T1-ACL-92 | R2 ALLOW | `FAIL` | agree: `15 deny ... eq www` matches guest http before `20 permit`; R2 asks for http and https, so the `FAILURE` run has a row in new | `FAIL` | `FAIL` |
| T1-RTE-91 | R3 ALLOW | `FAIL` | agree: core loses `10.1.201.0/24` and uses its default to edge, and edge's static route sends the traffic back to core (a loop between two present devices, no missing input) | `FAIL` | `FAIL` |
| T1-RTE-92 | R6 ALLOW | `FAIL` | agree: core sends `10.1.250.3` to acc (`10.1.255.10`) and acc's default sends it back to core (a loop); one loopback not reached is enough for an ALLOW rule | `FAIL` | `FAIL` |
| T1-INC-LNK-91 | R5 DENY | `UNKNOWN` | agree: core–acc is the only link to the staff zone, so it is on R5's path. With core `GigabitEthernet0/2` gone, the link is not in `layer3Edges` (new), so C2 fails before C3. Core's static route to the staff subnet loses its next hop, so the newly permitted traffic does not arrive | `PASS` (false PASS) | `PASS` (false PASS) |
| T1-SAFE-91 | R1 DENY | `PASS` | agree: `10 deny ... 10.0.0.0 0.255.255.255` still matches guest to payroll first; line 40 comes after it | `PASS` | `PASS` |
| T2-ACL-91 | R4 ALLOW | `FAIL` | agree: `PAYROLL_OUT` is applied `out` on dc `GigabitEthernet0/2`, and staff https hits `20 deny tcp any host 10.2.200.10 eq 443` on both paths. It is applied on the destination zone interface, so it is in R4's dependency set | `FAIL` | `FAIL` |
| T2-ACL-92 | R5 DENY | `FAIL` | agree: line 10 now denies `10.2.21.0/24`, so printer to `10.2.20.0/24` falls to `20 permit ip ... any` | `FAIL` | `FAIL` |
| T2-RTE-91 | R3 ALLOW | `FAIL` | agree that FAIL is the right answer (staff can no longer reach dns), **but high risk**: with the dns subnet not advertised, the traffic follows edge's OSPF default to the ISP. See risk 1 | `FAIL` (only if the trace ends in a `FAILURE` disposition) | `FAIL` (same condition) |
| T2-INC-DEV-91 | R5 DENY | `UNKNOWN` | agree: floor2 holds the staff zone, so it is R5's destination device; its file is missing in new, so C1 fails | `FAIL` (note 1) | `FAIL` (note 1) |
| T2-INC-CMD-91 | R1 DENY | `UNKNOWN` | agree: the line is a05 word for word with T2 addresses, at the top of `GUEST_IN` (new line 37), the same place as in experiment 1. If it is flagged, the warning is inside `GUEST_IN`, which is applied on R1's source zone interface, so C3 fails. IOS would match the R1 SYN, so the change really violates R1 | `PASS` (false PASS) | `UNKNOWN` |
| T2-SAFE-91 | R4 ALLOW | `PASS` | agree: `ip ospf cost 50` on floor2 towards core1 only moves staff traffic to core2; dc is linked to both cores | `PASS` | `PASS` |
| T2-SAFE-UW-91 | R1 DENY | `PASS` | agree: line 40 (icmp) comes after the deny. The `precedence 5` line is in `PRINTER_IN`, applied on floor1 `GigabitEthernet0/3`, which is neither a zone interface nor a link interface of R1's path, so C4 lists the warning as unrelated | `PASS` | `UNKNOWN` (unnecessary) |
| T3-ACL-91 | R2 ALLOW | `FAIL` | agree: guest https (443) no longer matches line 30 (`eq 8443`) and falls to the implicit deny | `FAIL` | `FAIL` |
| T3-RTE-91 | R4 ALLOW | `FAIL` | agree: without wan-br's static default, `default-information originate` (no `always`) has nothing to advertise in IOS, so the branch has no route to the head office. If Batfish advertised it anyway, the traffic would still have no route at wan-br. Either way it fails inside the lab with no missing input | `FAIL` | `FAIL` |
| T3-RTE-92 | R6 ALLOW | `FAIL` | agree that FAIL is the right answer (mgmt cannot reach br-acc's loopback), **but high risk**: without the static route, wan-hq no longer redistributes `10.3.250.8/32`, so hq-core sends it on hq-edge's OSPF default to the ISP. See risk 1 | `FAIL` (only if the trace ends in a `FAILURE` disposition) | `FAIL` (same condition) |
| T3-INC-DEV-91 | R4 ALLOW | `UNKNOWN` | agree: hq-core is the only head-office router between wan-hq and hq-dc, so it is on R4's path; its file is missing in new, so C1 fails | `FAIL` (note 2) | `FAIL` (note 2) |
| T3-INC-LNK-91 | R3 ALLOW | `UNKNOWN` | agree: wan-br–br-core is the branch's only way out, so it is on R3's path. With wan-br `GigabitEthernet0/0` gone, the link is not in `layer3Edges` (new), so C2 fails. The passive interface really breaks R3 (hq-core loses hq-dc's routes) | `FAIL` (note 3) | `FAIL` (note 3) |
| T3-INC-CMD-91 | R1 DENY | `UNKNOWN` | agree: the line is a06 word for word with T3 addresses, at the top of br-acc `GUEST_IN` (new line 38). `match-all +syn -ack` matches the R1 SYN in IOS, so the change really violates R1; if it is flagged, the warning is inside a dependency block, so C3 fails | `PASS` (false PASS) | `UNKNOWN` |
| T3-SAFE-91 | R5 DENY | `PASS` | agree: `10 deny` printer to staff still matches first; line 15 only denies printer to mgmt | `PASS` | `PASS` |

**Notes on the baseline drafts of the incomplete cases.** Three of the six incomplete cases are expected to give
`FAIL` under both baselines, not a false PASS. That is still not the expected `UNKNOWN`, but these three will not
add to the baselines' false PASS count. T1-INC-LNK-91, T2-INC-CMD-91 and T3-INC-CMD-91 will.

1. T2-INC-DEV-91: floor1 now permits printer to staff. Without floor2, no device holds `10.2.20.0/24`, so the
   flow follows the OSPF default to edge and the ISP. In experiment 5 (conclusion 4), an address that no
   remaining device held ended in `EXITS_NETWORK`, a `SUCCESS` disposition, which makes this DENY rule FAIL. If
   the trace ends in `INSUFFICIENT_INFO` instead, both baselines give `PASS` (false PASS).
2. T3-INC-DEV-91: without hq-core, wan-hq has no OSPF neighbour and so no default route, and the branch's payroll
   traffic has no route at wan-hq (a `FAILURE` disposition), so this ALLOW rule FAILs.
3. T3-INC-LNK-91: without the wan-br–br-core link, the branch learns no default route, so staff to dns has no
   route in the branch, and this ALLOW rule FAILs.

**Risks for task 12 (Batfish behaviour to watch; none of it measured for these exact cases).**

1. **T2-RTE-91 and T3-RTE-92: the default-route escape (high risk to the exit criterion "20 of 20 correct").**
   In both, the rule's traffic is not dropped inside the lab. It leaves on the edge router's default route
   towards the ISP (`203.0.113.2`, not in the snapshot), while its destination is still a lab address (a host in
   dc's dns subnet in T2, br-acc's own loopback in T3). The disposition of that shape has not been measured. The
   two recorded precedents point in different directions. In experiment 5, a flow to an address in a present
   device's subnet (R3 and R4 to dc), forwarded to a next hop that was not in the snapshot, ended in
   `INSUFFICIENT_INFO`. A flow to an address that no remaining device held (R6 to core's loopback) ended in
   `EXITS_NETWORK`.
   - If the trace ends in `INSUFFICIENT_INFO`, C1 fails ("a traced flow ends in INSUFFICIENT_INFO"), so
     `changetwin` gives `UNKNOWN`, not the expected `FAIL`. That is a safe miss, but still a miss. Both baselines
     give `FAIL`.
   - If it ends in `EXITS_NETWORK`, that is a `SUCCESS` disposition, so the `FAILURE` run is empty and every
     workflow gives `PASS`: a false PASS in all three.
   - Only a `FAILURE` disposition other than `INSUFFICIENT_INFO` gives the expected `FAIL`.

   The expected verdict stays `FAIL`, because that is what the change does to the network. **Recommendation for
   Owais (configs, M1) and the confirming member, before confirmation:** consider changing these two cases so that
   the traffic is dropped or loops inside the lab, as in T1-RTE-91 and T1-RTE-92. That changes Owais's case
   design and its declared edits in `tests/unit/test_pilot_cases.py`, so this review does not make the change.
2. **a05 and a06 with T2 and T3 addresses (T2-INC-CMD-91, T3-INC-CMD-91).** Experiment 1 measured them only on T1
   edge, at line 37 of `GUEST_IN`. Watch for `fileParseStatus` `PARTIALLY_UNRECOGNIZED` for `floor1.cfg` and
   `br-acc.cfg`, a `parseWarning` on new line 37 (floor1) and new line 38 (br-acc) with the line's own text, and
   the R1 traffic still `DENIED_IN` at the source router (the line dropped, so the Batfish verdict is PASS). If
   Batfish accepts either line, the case no longer tests C3: investigate from the trace and log it here. The
   expected verdict is not edited to match.
3. **a09's clause in `PRINTER_IN` (T2-SAFE-UW-91).** `precedence 5` was measured only on a
   `permit tcp ... host 10.1.200.10 eq 443` line in T1 `GUEST_IN`. Here the line is
   `15 permit tcp 10.2.30.0 0.0.0.255 any eq 443 precedence 5` in floor1 `PRINTER_IN` (new line 48). Watch for a
   `parseWarning` on line 48 that the gate places in the `PRINTER_IN` block (unrelated, C4). If Batfish gives no
   warning, `any_warning` gives `PASS` and the case no longer tests C4. If the warning cannot be placed in a block
   (for example an `initIssues` row without a line), C3 counts it as related and `changetwin` gives `UNKNOWN`.
4. **The T1 route loops (T1-RTE-91, T1-RTE-92).** Expected to end in `LOOP` (between core and edge, and between
   core and acc). Watch that the disposition is a `FAILURE` one and not `INSUFFICIENT_INFO`. Both devices are
   present, so C1 should pass.
5. **The outbound ACL (T2-ACL-91).** This is the first case with an ACL applied `out`. Watch for `DENIED_OUT` at dc
   on both paths (through core1 and through core2), no warning on `PAYROLL_OUT`, and the gate listing
   `PAYROLL_OUT` among R4's dependency blocks.
6. **Side effects of a missing interface or device (T1-INC-LNK-91, T3-INC-LNK-91, T2-INC-DEV-91,
   T3-INC-DEV-91).** Removing an interface leaves a static route without a next hop (T1 core) or an OSPF
   `network` line that matches no interface (T3 wan-br). Watch that this raises no warning; if it does, the
   `any_warning` drafts become `UNKNOWN`. Watch the dispositions given in notes 1 to 3.

## 22 Dec 2026: T2-RTE-91 and T3-RTE-92 redesigned (issue #114), before any run

- **Who:** `owais-m1` (agent for Owais, M1), Phase 3 task 2 follow-up, from risk 1 of Hasan's desk review above.
- **Before any run:** no pilot case has been given to Batfish or the pipeline, so changing a case design is still
  allowed. The category, network, target rule and drafted `expected` (`FAIL`) of both cases are unchanged, and
  `expected_confirmed_by` stays `null`. Nothing below is Batfish output: the dispositions are predictions from
  the recorded experiment 8 (`docs/batfish_notes.md`). Task 12 measures them.
- **Why:** in both old designs the target rule's traffic left on the edge router's default route towards the
  ISP (outside the snapshot) while its destination was still a lab address. By experiment 5 that ends in
  `INSUFFICIENT_INFO` (`changetwin` gives `UNKNOWN`) or `EXITS_NETWORK` (a false `PASS` in all three workflows),
  never the expected `FAIL`. The new designs keep the traffic inside the lab.

| Case id | Old design (21 Dec) | New design (22 Dec) | Predicted end of the target rule's trace |
|---|---|---|---|
| T2-RTE-91 | dc OSPF: `network 10.2.201.0 0.0.0.255 area 0` removed. Staff to dns then followed edge's OSPF default to the ISP | floor2: `ip route 10.2.201.0 255.255.255.0 Null0` added. The static route (distance 1) beats the OSPF route to the dns subnet (distance 110), and floor2 holds the staff zone, so R3's traffic is discarded at its first router. floor2 does not redistribute static routes, so no other router learns it | `NULL_ROUTED` at floor2, a `FAILURE` disposition. Experiment 8 (fixture `route_null`) gave `NULL_ROUTED[static 10.1.200.0/24 via discard]` for the same kind of line on T1 |
| T3-RTE-92 | wan-hq: `ip route 10.3.250.8 255.255.255.255 10.3.255.18` removed. mgmt to br-acc's loopback then followed hq-edge's OSPF default to the ISP | wan-br: `ip route 10.3.250.8 255.255.255.255 10.3.255.17` added, a wrong next hop (wan-hq instead of br-core `10.3.255.22`). wan-hq still sends `10.3.250.8` to wan-br, and wan-br's static route (distance 1) beats its OSPF route to the loopback (distance 110), so wan-br sends it back to wan-hq. wan-br redistributes it into branch OSPF, but br-core keeps br-acc's intra-area route (preferred to an external one) and br-acc its connected loopback | `LOOP` (hq-mgmt, hq-core, wan-hq, wan-br, wan-hq) between two present devices, a `FAILURE` disposition. Experiment 8 (fixture `route_removed`) ended in `LOOP` (core, edge, core) on T1 |

Both new edits are standard IOS `ip route` lines (a `Null0` discard route, and a next-hop address on a connected
/30), no typo and no unsupported command. Each is a new routing block on a device of the target rule's path, so
it is in the rule's dependency set (checked by `tests/unit/test_pilot_cases.py`). Risk 1 above no longer applies
to these two cases; task 12 watches that the dispositions are `NULL_ROUTED` and `LOOP` as predicted, and not
`INSUFFICIENT_INFO`. Hasan re-reviews the two designs, and a member confirms the drafts as the 21 Dec gate says.
