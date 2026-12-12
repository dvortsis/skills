## 5. Evidence and verification standard

### 5.1 Evidence classes

| Class | Meaning |
|---|---|
| E1: Reproduced | Directly observed behavior from a safe reproducible test, benchmark or execution at the recorded baseline |
| E2: Verified static | Direct source/configuration/contract inspection with a clear, traceable reasoning chain |
| E3: Documented | Supported by project documentation or an authoritative external standard, but actual behavior not verified |
| E4: Inferred | Reasonable hypothesis from incomplete evidence; explicitly state assumptions and validation needed |
| E5: Unavailable | Required evidence or environment cannot be accessed; no substantive verification claim |

Evidence class is not severity. A potential critical security issue supported only by inference remains potentially critical, but must be labeled unverified and investigated safely. Do not report a vulnerability as confirmed without adequate evidence.

Record repository-relative file paths, symbols and line ranges where available, revision, requirement IDs, test commands and results, source URLs/versions for external guidance, and relevant environment details. Prefer small redacted excerpts over full sensitive files. Use stable evidence IDs (`E-001`, etc.) to link findings to supporting observations.

### 5.2 Test and performance rules

- Record exact command, working directory, revision, dependency/tool versions, input/fixture, environment, execution date, exit status, and relevant output or artifact. Mark unavailable fields as such.
- Distinguish a test that passed, failed, skipped, was not run, or was blocked. A passing build is not proof of all functionality, and a passing test suite is not proof of security or full coverage.
- For performance claims, document workload, dataset distribution and size, hardware, cache state, concurrency, durability/security configuration, warmup and repetitions. Compare equivalent conditions and report relevant latency percentiles, throughput and resource usage. Avoid claims of superiority based solely on library documentation or popularity.
- For reliability, distinguish process termination from operating-system crash and power loss. Do not extrapolate one test to a stronger guarantee. Use isolated fault injection only when authorized.
- For security, prefer safe static analysis and bounded local verification. Do not disclose exploit payloads or secrets in a general report; describe risk and remediation with sufficient evidence.
- For accessibility and usability, combine applicable automated checks with task-based and keyboard/assistive-technology checks where feasible. Automated tests alone do not establish conformance.
- For dependencies, distinguish documented capability, actual integration feasibility, license compatibility, maintenance evidence and measured performance. Recommend additions/replacements only if benefits justify cost and risks.

## 6. Finding classification

### 6.1 Finding type (independent of severity)

| Type | Definition |
|---|---|
| Defect | Implemented behavior contradicts an approved requirement or necessary invariant |
| Design risk | Architectural/design weakness likely to cause material harm or rework |
| Security/privacy risk | Potential or confirmed weakness in protection or data handling |
| Unexpected gap | Required capability absent or incomplete when it should already exist |
| Planned work | Intentionally unfinished requirement; track in roadmap rather than inventing a defect |
| Temporary implementation | Mock, stub, bypass, workaround or provisional choice requiring explicit retirement criteria |
| Validation gap | Claim or requirement lacks sufficient test/inspection evidence |
| Blocker | Issue preventing meaningful verification or dependent development |
| Optimization | Evidence-supported improvement to resource use, performance or simplicity |
| Optional enhancement | New value not required for approved scope; backlog only |
| Positive assurance | Existing solution is appropriate; retain it (record in coverage rather than inflating finding counts) |

### 6.2 Severity

| Severity | Definition | Disposition |
|---|---|---|
| Critical (P0) | Credible catastrophic harm: serious security exposure, irreversible data loss, fundamental architecture failure, or equivalent safety/legal impact | Stop affected unsafe work; blocks affected release; urgent verification/remediation |
| High (P1) | Significant functional, security, reliability, performance or usability failure; major foundational blocker or likely costly rework | Resolve before dependent work or affected release, as applicable |
| Medium (P2) | Material but bounded weakness or manageable risk | Prioritize according to user impact, dependency order and effort |
| Low (P3) | Minor deficiency or refinement with limited impact | Address when justified |
| Optional (P4) | No established deficiency; potential enhancement | Proposal backlog; not a release gate |

Rate actual impact, likelihood/exposure and affected scope. Do not assign P0/P1 merely because a feature is planned or a best-practice checklist item is absent. A planned foundational task may still be a dependency blocker without being a defect. Confidence (high/medium/low) is independent of severity. Effort (XS/S/M/L/XL/unknown) is a relative estimate, not a time promise. Explain each rating for material findings.

### 6.3 Audit-area disposition

Every audit ID receives one of:

- **Reviewed, no material findings**: applicable scope examined with sufficient evidence for stated conclusions; not a certification.
- **Reviewed, findings recorded**: applicable scope examined and material findings linked.
- **Partially reviewed**: some evidence inspected; identify uncovered scope and why.
- **Blocked / not verified**: cannot substantiate a conclusion; identify exact prerequisite.
- **Not applicable**: justify using actual project scope/architecture, not lack of time or access.

Track implementation maturity separately. An area can be reviewed at design level while its runtime behavior remains unverified. Record this explicitly. Do not equate a report with completed remediation.

## 7. Scope and rework safeguards

- Do not treat intentionally unfinished features as unexpected defects. Check approved milestone expectations, dependencies and user-visible behavior.
- Do not polish or refactor components already approved for replacement; record only material risks that affect current or dependent work.
- Do not prescribe broad rewrites without comparative evidence, a migration plan, acceptance criteria and explicit approval.
- Do not propose a custom replacement for a proven library unless integration, license, security or performance constraints justify it. Equally, do not introduce a dependency when existing code or a standard library is sufficient.
- Do not optimize hypothetical bottlenecks as though measured. Use representative workload evidence or mark the recommendation as an experiment.
- Do not remove features based solely on suspected low use. For production, assess authorized usage evidence, commitments and compatibility; for unfinished work, assess approved scope and user value.
- Do not silently change scope, acceptance criteria, release gates or authoritative requirements. Label changes as proposals with decision owners.
- Do not run independent subagents on the same exhaustive review without a defined cross-check objective. Share relevant evidence and avoid duplicated test runs.
- Do not produce generic findings that could apply to any codebase without showing the actual project condition. Mark general opportunities as optional or validation questions.
- No arbitrary target for number of findings, code changes, test count or review rounds. Stop when objective coverage and evidence criteria are met.

## 8. Required specialist deliverable schema

For each specialist report include baseline, execution mode, assigned IDs, scope inspected, exclusions, commands/tests, summary, per-area coverage rows, findings, positive assurances, cross-domain dependencies, blockers and evidence references. Each finding must use this template:

```markdown
### [Temporary specialist ID]: [Specific finding title]
- Primary audit ID / related IDs:
- Type / severity / confidence / evidence class:
- Affected requirements, components, platforms and implementation maturity:
- Observed condition:
- Expected condition and source of expectation:
- Evidence references and reproduction steps (if applicable):
- Impact, likelihood/exposure and preconditions:
- Root cause or suspected cause (label uncertainty):
- Simplest recommended remedy:
- Alternatives and tradeoffs (when consequential):
- Dependencies, migration/compatibility risks, relative effort:
- Acceptance criteria and verification procedure:
- Recommended disposition (fix now, before dependency, before release, planned, defer, accept risk, or decision required):
- Limitations / open questions:
```

The parent assigns final stable IDs (`F-001`, etc.) after deduplication and retains mappings to specialist IDs. Use concise references; do not duplicate the same evidence in multiple sections unnecessarily.
