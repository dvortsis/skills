---
name: test-triage
description: Watch, diagnose and act on test runs quickly and with few tokens. Use when running or watching any test (unit, integration, end-to-end, CI, benchmark, soak, scale or long-running performance run), when a test fails, hangs, gets slower or flakes, when deciding whether to continue a run or stop, fix and restart, on a first run with no baseline, or when setting up a project so its test problems are caught early. Scripts (standard library Python) watch a run from the side and wake the agent only when needed, reduce logs to masked templates, and compare runs with their history.
---

# Test triage

Get from "a test shows a problem" to the right action in minutes, and spend agent tokens only on decisions. Code watches; agents decide.

## Size the run first

| Run | Use |
|---|---|
| **Short** (under about 10 minutes, cheap to repeat): unit, integration, most CI jobs | Workflow A. No watcher. |
| **Long or costly** (hours, shared hardware, a gate): soak, scale, benchmark, long e2e | Workflow B. The full method. |
| **A regression between two builds** | Workflow C. |

## Five rules

1. **Code watches, agents decide.** A script reads progress, applies rules and exits only when an agent is needed. No agent polls a healthy run.
2. **Cheap rung first.** Before an expensive run, the cheaper rung (a small benchmark, or a run at 1/50 scale) must pass *within its baseline band* on the same commit, not just exit 0. The project's authority can waive this; it lowers risk, it doesn't remove it (some effects only show at scale).
3. **Digest before delete.** When a clean-up deletes logs or data, run `digest.py` first. Evidence lost at clean-up costs a whole re-run.
4. **Decide actions before the run.** Each trigger gets `stop`, `escalate` or `annotate`, and who authorised it, in `expectations.json`. The agent nearest the run then acts without a round trip. Anything destructive or outward still needs the project's own authority.
5. **A valid, accepted run joins the history** for its machine kind (fingerprint). Compare against the last few accepted runs, not just the previous one, so slow drift doesn't become normal.

## Workflow A: short tests and CI failures

1. Run `python scripts/digest.py <log>` (or pipe CI output to `-`) and read the digest, not the raw log.
2. Classify, in this order: **environment** (machine, network, disk, dependency service), **harness or test bug**, **product regression**, **flake**, or **the expectation was wrong**. A flake is a test that both passes and fails on the same commit and conditions; see [flaky.md](references/flaky.md).
3. Reproduce with the cheapest test that shows it (one test, one seed, one input). Fix it, or escalate with one message (format in [waking-and-reporting.md](references/waking-and-reporting.md)).
4. Read the raw log only for a stated need the digest can't meet, and only the lines around the template you need.

## Workflow B: long or costly runs

1. **Write the run contract,** `expectations.json`: the ordered steps with expected times and budgets (and where each number came from), the deadline, hard limits, and the trigger → action table. No baseline yet? Use [first-run.md](references/first-run.md).
2. **Instrument:** the run appends JSON lines (`progress` at least every few minutes, `error` with a code, `done` or `failed`). Format: [run-record.md](references/run-record.md). Can't change the run? Use `--log` with a regex or `--progress-cmd`.
3. **Run the cheap rung** on the same commit and compare it (`compare.py check`). Don't start the long run if it's outside its band, unless the project waives the gate.
4. **Start the watcher in the background**, then stop spending tokens until it exits:
   `python scripts/watch.py --events run/events.jsonl --expect expectations.json --out run/watch --pidfile run/server.pid`
   Exit codes: `0` done, `10` stop or escalate trigger, `20` no new input (heartbeat), `30` input lost, `40` `--max-wait` reached. Annotate triggers never exit.
   - `--progress-cmd` takes the rest of the command line, so put it last.
   - Started again with the same `--out` and the same `run` name, the watcher resumes from `state.json`: fired triggers stay fired. `--fresh` starts over.
5. **On exit, read `packet.json`**: the trigger, the value against the expectation, the projection, the last samples and the machine. Then classify and attribute with [triggers-and-actions.md](references/triggers-and-actions.md): its resource-pattern table turns the numbers into a likely cause and the cheapest test that separates the candidates.
6. **Continue, or stop and restart?**
   - **Stop now** if a hard limit is projected to be breached, the result can no longer be accepted, or what's still to learn can be had more cheaply on a smaller rung.
   - **Continue** if later steps give first-ever measurements no cheaper rung can. Meanwhile, attribute on a small, fast reproduction (bisect the changes on the cheap rung), not on the long run.
7. **Act within the table,** and send one message with numbered steps and the evidence.
8. **Record:** if the run was valid and someone with authority accepts it, `compare.py accept run.json --history results/history --by <role>`.

## Workflow C: a regression between builds

1. `python scripts/compare.py check run.json --history results/history`. It labels its evidence (`n>=5`, `few-samples`, `single-sample`) and lists other machine kinds apart. Read [comparison.md](references/comparison.md) before trusting a verdict.
   - Exit `1`: a gated metric is worse. Exit `3`: a gated metric has no baseline on this kind of machine, so the gate wasn't applied; treat that as "not checked", never as a pass. Exit `2`: bad input, including a missing history folder.
2. Check the context diff (build, config, kernel, runtime) before blaming code.
3. Bisect the commit range on the cheapest rung that reproduces it (`git bisect run` with a script that runs that rung and `compare.py`).

## Token rules

- Never poll. Wait on the watcher's exit (see [waking-and-reporting.md](references/waking-and-reporting.md) for each agent host).
- A coordinator reads only `status.json`'s `updated` age and `state`. Stale counts as escalate. That one read replaces a periodic health check.
- When woken: `packet.json` first, then the digest, and raw logs only on a stated need.
- Messages use the fixed format: what fired, the number against the expectation, the likely cause class, the decision needed or taken.

## Privacy

Digests and packets mask numbers, hashes, paths, addresses, hostnames, e-mail addresses, quoted strings and project terms (`--terms`, masked before anything else). A digest template shows its words only when its varying parts became `<*>` or it came from at least 5 lines; rarer ones are shown as their shape (`--show-rare` after a review). Progress sources keep only numbers and identifier-like words. Masked is not scrubbed: review a digest before it leaves the machine. The fingerprint never holds a hostname, user name or address.

## Scripts and references

| File | Use it for |
|---|---|
| `scripts/watch.py` | Watching a run from the side (Workflow B). `--help` lists every option. |
| `scripts/digest.py` | Reading any log cheaply; evidence before clean-up. |
| `scripts/compare.py` | `check` a run against history or first-run priors; `accept` a valid run. |
| [run-record.md](references/run-record.md) | Event lines, `expectations.json`, run records, priors, fingerprint. |
| [first-run.md](references/first-run.md) | Expectations and checks when there's no baseline. |
| [comparison.md](references/comparison.md) | Noise, repeats, single samples, drift, change-point tools. |
| [triggers-and-actions.md](references/triggers-and-actions.md) | The triggers, the resource-pattern table, the action table, escalation. |
| [flaky.md](references/flaky.md) | Telling and fixing flaky tests. |
| [waking-and-reporting.md](references/waking-and-reporting.md) | How each agent host waits; what to read; the message format. |
| [worked-example.md](references/worked-example.md) | The method replayed on a real scale-test incident. |

Run the scripts' tests with `python -m unittest discover -s scripts -p "test_*.py"`. Process and machine sampling read `/proc` and work on Linux only; on macOS and Windows the watcher lists those rules as inactive in `status.json`.
