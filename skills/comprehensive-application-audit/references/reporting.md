## 10. Cross-cutting checks and reconciliation rules

The following checks run across all audit areas; they are not additional numbered audits.

- **Requirement preservation:** For every proposed removal, rewrite or behavior change, identify affected approved requirements, interfaces, data and user workflows; explicitly state what must remain unchanged.
- **Security/performance balance:** Do not propose throughput improvements that disable validation, durability, authorization or privacy protections without an explicitly approved and safe tradeoff. Compare like-for-like configurations.
- **Simplicity/reliability balance:** Do not remove justified isolation, transactional guarantees, failure containment or safety mechanisms merely to reduce component count.
- **Identity and consistency:** Trace ownership of shared state and authoritative data; ensure caches, indexes, derived records and external side effects have defined consistency/recovery semantics.
- **Observability/privacy balance:** Collect useful diagnostic evidence with minimal sensitive exposure; do not recommend telemetry merely to satisfy an audit.
- **Portability:** Distinguish common business logic from platform-specific integration. Do not claim feature parity without appropriate evidence.
- **Evidence reuse:** A test or source can support multiple audit IDs. Reference it once and link all relevant areas; do not multiply findings or rerun expensive tests without reason.
- **Roadmap vs defect:** A planned item may be an important blocker but is not automatically a bug. Preserve its real status and sequence.
- **Root cause vs symptom:** Merge symptoms with a common remedy when justified; retain distinct impacts and affected requirements. Keep independent defects separate even when related.
- **Risk acceptance:** Only an authorized decision owner may accept residual risk or waive a requirement. Document proposed acceptance; do not assume approval.

## 11. Required comprehensive final report

Produce a readable, self-contained Markdown report. If the environment supports files, use the artifact names below under a new, user-approved report directory (default `audit-report/` within the authorized working area, or a separate scratch/output directory if repository writes are disallowed). Never overwrite existing reports without permission. If file output is unavailable, return equivalent sections in the response and disclose the limitation.

### 11.1 Required report structure

1. **Executive summary:** Project/stage, review objective, overall assessment, top risks and the most important corrective decisions. State what was actually audited and whether release readiness was assessed.
2. **Scope and baseline:** Revision, environment, components, supported platforms, instructions, inputs, assumptions, excluded areas, tools and evidence limitations. Record baseline failures and test constraints.
3. **Current-state assessment:** Observed architecture/topology, implemented/partial/planned/blocked functionality, data flows, critical interfaces and trust boundaries as applicable. Distinguish documented design from observed implementation.
4. **Audit coverage summary:** Counts by disposition, plus complete 58-row matrix (ID, name, owner, applicability, implementation maturity, disposition, evidence class/IDs, findings, remaining verification). Totals must reconcile to 58. A nonapplicable row must include a reason.
5. **Consolidated findings:** Unique final IDs, severity/type/confidence, evidence, impacts, root causes, recommendations, alternatives where justified, dependencies, effort, acceptance criteria and disposition. Sort by severity then dependency/impact. Link all related audit IDs and requirements.
6. **Detailed audit conclusions by area:** Concise area-specific assessment of actual findings, positive assurances, verification performed and unresolved evidence. Reference the consolidated findings; do not duplicate their full text.
7. **Cross-domain synthesis:** Contradictions resolved/unresolved, common root causes, architecture and dependency tradeoffs, risks of proposed changes, and existing components that should be retained unchanged.
8. **Prioritized remediation and development roadmap:** Group findings into dependency-aware work packages. Show prerequisites, affected requirements, effort, risks, acceptance tests and approval gates. Distinguish urgent fixes, foundational blockers, planned work, pre-release gates, validation experiments and optional backlog. Do not estimate dates without evidence.
9. **Requirements and release gates:** Trace approved requirements to implementation and evidence; state which gates pass/fail/not tested/not applicable. For unfinished projects, show future release criteria and blockers; do not imply present production readiness.
10. **Verification record:** Test/benchmark results, exact commands and environment, failures/skips, limitations, reproducibility and references to evidence artifacts. Separate observations from forecasts.
11. **Outstanding decisions and residual risks:** List concrete unresolved questions, decision owners, required evidence, impact of delay and recommended disposition. Clearly indicate where user approval is required.
12. **Final independent review and conclusion:** Record actual reviewer(s), cross-checks, coverage gaps, duplicate elimination, remaining critical/high items, audit completion status and next recommended action. State that no code was changed unless separately authorized and accurately report any actual changes.

### 11.2 Supporting artifacts

| Artifact | Required content |
|---|---|
| `FINAL_AUDIT_REPORT.md` | Complete consolidated report as above |
| `AUDIT_COVERAGE.csv` | Exactly 58 data rows, one per ID; columns: audit_id,title,owner,applicability,maturity,disposition,evidence_ids,finding_ids,limitations |
| `FINDINGS.csv` | One row per unique final finding; columns: finding_id,title,primary_audit_id,related_audit_ids,type,severity,confidence,evidence_class,requirement_ids,evidence_ids,affected_components,recommendation,effort,dependencies,disposition,acceptance_criteria |
| `EVIDENCE_INDEX.md` | Evidence IDs, source paths/URLs, revision, commands, environment, dates, results and limitations; no secrets |
| `REMEDIATION_ROADMAP.md` | Dependency-ordered work packages, finding/requirement links, prerequisites, acceptance criteria and decision gates |
| `specialists/` | Raw specialist reports or structured handoffs, retained for traceability if available; redact sensitive information |

The final report is authoritative; companion artifacts must agree with it. Use valid CSV escaping and UTF-8. If a report is delivered inline rather than through files, preserve the coverage and finding tables; do not claim files were created when they were not.

### 11.3 Summary decision categories

Report separate conclusions for:

- Audit coverage: complete, partial or blocked.
- Evidence confidence: supported conclusions and areas not verified.
- Project state: stage and implementation completeness; do not confuse with audit coverage.
- Release assessment (if applicable): ready for specified release scope, not ready, or not assessed; identify criteria and blockers.
- Remediation: recommended, authorized, implemented or verified (only use the latter two if actual work and evidence exist).

Do not compute a misleading overall percentage or numeric quality score. A coverage ratio may be reported with explicit denominator and dispositions, but it is not a measure of product quality or security.

## 12. Completion and stopping criteria

The parent may conclude the audit when all of the following hold, or clearly report the specific exceptions as incomplete:

- All 58 audit IDs have an explicit disposition and owner; no ID is silently omitted.
- Each applicable area has evidence or an explicit limitation/blocker; nonapplicability is justified.
- Material findings are deduplicated, traceable to evidence and classified consistently.
- Critical/high findings and major architectural recommendations have received targeted independent verification or are explicitly marked unverified.
- Cross-domain conflicts and requirements implications are reconciled or escalated.
- The roadmap orders prerequisites before dependent work and includes concrete acceptance criteria.
- Tests and benchmarks are accurately reported, including failed, skipped and unrun checks.
- The parent has completed one reconciliation review and bounded follow-up review, with no remaining unaddressed material reporting defects within available evidence and budget.
- The report and supporting artifacts agree; sensitive data is not exposed; the starting project state is preserved except authorized report artifacts.

**An audit can be complete while the application has serious unresolved defects.** Do not fix issues to make the audit appear complete. Do not run indefinite review loops, seek subjective 100% agreement, or keep generating recommendations without new evidence. If scope, time, access or tooling prevents completion, deliver the best supported partial report with the exact missing checks and next steps. Escalate newly discovered urgent risks promptly without unsafe actions.

## 13. Optional implementation follow-up (not authorized by this document)

If the user later authorizes remediation, use the final findings and roadmap to define explicit work packages. Require scoped changes, baseline preservation, regression tests, independent review, rollback/compatibility planning where needed, and updated evidence. Keep the audit findings historically traceable; mark remediation status only after verifying actual changes. Do not interpret an audit recommendation as authorization to execute it.
