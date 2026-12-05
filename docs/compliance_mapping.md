# Compliance mapping: what ChangeTwin evidence can support

- **Status:** Phase 1 document (ADR 0013, item 2). Shown in the report and the change record from Phase 3.
- **Last checked:** 5 Dec 2026 against the official sources listed in section 4.

## 1. What this document is, and what it is not
This table names industry controls for which a ChangeTwin result **provides supporting evidence**. It never
says that ChangeTwin makes anything compliant, and it must not be quoted that way.

- Compliance is a property of an organisation's real environment, judged by its auditor or qualified assessor.
  ChangeTwin analyses a **model** of a network (configs given to Batfish) **before** a change is deployed. It
  never sees the deployed network.
- ChangeTwin's lab networks are fictional. The "payroll" zone is not a cardholder data environment (CDE); the
  PCI DSS rows describe how an organisation whose protected segment *is* a CDE could use a rule of the same kind.
- Control text is paraphrased in our own words. Read the official text before relying on any row.
- **Verified** means the control ID and its subject were checked against the official source in section 4 on
  the date above. **Unverified** means the official text could not be read; those rows are listed for a member
  with access to confirm, and the report and change record never show them until a reviewed pull request marks
  them verified.

## 2. Mapping
| ChangeTwin evidence | Control | Our paraphrase of the control's subject | How the evidence supports it | Status |
|---|---|---|---|---|
| R1 (guest to payroll DENY) and R5 (printer to staff DENY) verdicts, with the coverage gate | NIST SP 800-53 Rev. 5 **SC-7** Boundary Protection | Monitor and control communications at external and key internal managed interfaces | Shows, for a proposed change, whether traffic between two internal segments stays blocked, and refuses PASS when an input is missing | verified |
| R1 and R5 | PCI DSS v4.0 **1.3** (and **1.3.1**, **1.3.2**) | Network access to and from the CDE is restricted, inbound and outbound to what is necessary | Where the protected segment is a CDE, a DENY rule of this kind is evidence that the change keeps unneeded access to it closed | verified |
| R1, R2, R5, R6 | CIS Controls v8.1 **Control 12** Network Infrastructure Management | Actively manage network devices (track, report, correct) | A per-change, per-rule report on the effect of a router configuration change | verified (v8.1; see section 4) |
| R1 to R6, lint findings (ADR 0013 item 9) | CIS Controls v8.1 **Control 4** Secure Configuration of Enterprise Assets and Software | Establish and maintain secure configuration of assets, including network devices | Flags risky ACL patterns and broken rules before a configuration is changed | verified (v8.1; see section 4) |
| R1 and R5 | ISO/IEC 27001:2022 Annex A **8.22** | (title and text not checked; see section 4) | Evidence that segments meant to be separated stay separated after the change | **unverified** |
| R1 to R6 | ISO/IEC 27001:2022 Annex A **8.20** | (title and text not checked; see section 4) | Evidence that the network's access rules still hold after the change | **unverified** |
| The whole check: verdicts, reasons, root cause, unintended impact (ADR 0007) | NIST SP 800-53 Rev. 5 **CM-4** Impact Analyses | Analyse changes for security and privacy impact before they are implemented | The result is a written pre-deployment analysis of the change's security effect on six named rules and on zone-to-zone traffic | verified |
| The change record (ADR 0013 item 1) | NIST SP 800-53 Rev. 5 **CM-3** Configuration Change Control | Review proposed changes with explicit consideration of security impact, and document the decision | Gives the reviewer the security analysis to consider; the decision itself is recorded by people | verified |
| The whole check | NIST SP 800-53 Rev. 5 **CM-3(2)** Testing, Validation, and Documentation of Changes | Test, validate and document changes before finalising them | Model-based validation and its documentation; it is not a test on the real system | verified (partial support) |
| The whole check | NIST SP 800-53 Rev. 5 **CM-4(1)** Separate Test Environments | Analyse changes in a separate test environment before production | Related only: a Batfish model is an analysis environment, not a test environment running the real software | verified (related, not equivalent) |
| The change record | PCI DSS v4.0 **1.2.2** | Changes to network connections and to network security control configurations are approved and managed through the change process of 6.5.1 | Supplies the analysis part of such a change ticket; approval stays with people | verified |
| Verdicts with reasons, root cause, rollback check (ADR 0013 item 4), change record | PCI DSS v4.0 **6.5.1** | Production changes follow procedures that include the reason and description, documented security impact, documented approval, testing that security is not harmed, and procedures to return to a secure state | Supports "documented security impact" and "testing that security is not harmed" (on the model), and the rollback check supports the "return to a secure state" plan | verified |
| The change record's evidence hashes and hash chain (ADR 0013 item 6) | NIST SP 800-53 Rev. 5 **CM-3** (documenting change decisions); PCI DSS v4.0 **6.5.1** (documentation) | Change decisions and records are documented | Lets a reviewer detect later edits to the stored analysis; it does not prevent edits | verified |
| The whole check | ISO/IEC 27001:2022 Annex A **8.32** | (title and text not checked; see section 4) | Pre-deployment analysis as input to a change process | **unverified** |

## 3. What ChangeTwin does **not** support
| Control | Why not |
|---|---|
| PCI DSS v4.0 **6.5.2** (after a significant change, confirm requirements are in place on the new or changed systems) | ChangeTwin works before deployment on a model; it never checks the deployed systems. |
| NIST SP 800-53 Rev. 5 **CM-4(2)** Verification of Controls (after the change, verify controls work as intended) | Same reason: no post-change verification on the real system. |
| Change approval itself (part of CM-3, PCI 1.2.2 and 6.5.1) | Approval is a human decision. ChangeTwin records no approval and has no user accounts. |
| Anything outside R1 to R6 and the ADR 0007 impact list | Other traffic, other device types, NAT, VPN and Wi-Fi are out of scope. |

## 4. Sources checked (5 Dec 2026)
| Framework | What was checked | Official source | Result |
|---|---|---|---|
| NIST SP 800-53 Rev. 5 | IDs and titles of SC-7, CM-3, CM-3(2), CM-4, CM-4(1), CM-4(2), and their statements | NIST's official OSCAL catalog, "Electronic (OSCAL) Version of NIST SP 800-53 Rev 5.2.0 Controls", <https://raw.githubusercontent.com/usnistgov/oscal-content/main/nist.gov/SP800-53/rev5/json/NIST_SP-800-53_rev5_catalog.json>, linked from the publication page <https://csrc.nist.gov/pubs/sp/800/53/r5/upd1/final> | verified |
| PCI DSS v4.0 | Requirement numbers and headings 1.2.2, 1.3, 1.3.1, 1.3.2, 6.5, 6.5.1, 6.5.2 | The requirement text printed in the PCI Security Standards Council's "Self-Assessment Questionnaire D for Merchants", for use with PCI DSS v4.0, April 2022: <https://listings.pcisecuritystandards.org/documents/PCI-DSS-v4-0-SAQ-D-Merchant.pdf>. The standard itself is behind the council's document-library agreement; v4.0.1 was not checked | verified (from the official SAQ) |
| CIS Controls | Numbers and titles of Controls 4 and 12 | <https://www.cisecurity.org/controls/secure-configuration-of-enterprise-assets-and-software> and <https://www.cisecurity.org/controls/network-infrastructure-management> (v8.1 pages). The v8 page, <https://www.cisecurity.org/controls/v8>, did not list the titles, so v8 is not separately confirmed. No safeguard numbers are cited | verified for v8.1 |
| ISO/IEC 27001:2022 | Annex A 8.20, 8.22, 8.32 | <https://www.iso.org/standard/27001> and the ISO Online Browsing Platform returned HTTP 403; the standard is sold, not published | **unverified**: a member with access to the standard (or to ISO/IEC 27002:2022) confirms the three IDs and titles in a reviewed pull request |

## 5. Keeping this document current
- A row changes status only in a reviewed pull request that names the source and the date checked.
- When a framework publishes a new version (for example PCI DSS v4.0.1 or a later NIST release), the rows are
  re-checked before the report shows them under the new version.
- The wording "provides supporting evidence for" is fixed. A test in Phase 3 checks that the report and change
  record templates never say "compliant".
