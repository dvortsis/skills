# Triggers, causes and actions

## Triggers (from `watch.py`)

| Trigger | Fires when | Default |
|---|---|---|
| `deadline` | The projected end passes the deadline less the margin | escalate |
| `stall` | Input arrives but `done` hasn't moved for `stall_s` | escalate |
| `disk_low`, `rss_high` | A limit in `limits` is crossed | escalate |
| `run_failed` | A `failed` event | escalate |
| `trend_drop` | The recent rate is below (1 − `trend_drop`) of the step's early rate | annotate |
| `efficiency_drop` | Work per CPU-second is below (1 − `efficiency_drop`) of the early or expected value | annotate |
| `rate_low`, `rate_high` | The smoothed rate is outside the step's `rate` band | annotate |
| `error` | The first `error` event with a new code (counts per code are in `status.json`) | annotate |
| `unknown_step` | An event names a step that isn't in the expectations | annotate |

The rate rules need `hysteresis` new progress samples in a row, and the limits `hysteresis` checks; `error`, `stall`, `run_failed` and `unknown_step` fire at once. Each fires once per step, and stays fired across a watcher restart. Exit 20 (heartbeat) means no new input at all; exit 30 means the input vanished.

## First split: which kind of cause

1. **Environment:** the machine, disk, network, another job on the box, a dependency service. Check the packet's machine samples and the context diff.
2. **Harness or test bug:** the driver, the test's own timing, a wrong expectation of the test itself.
3. **Product regression:** the code under test does more work, or waits more.
4. **Flake:** passes and fails on the same commit and conditions ([flaky.md](flaky.md)).
5. **The expectation was wrong:** the prior or budget was a guess. Say so and fix the contract; that's not a product bug.

## Second split: the resource pattern

Read the packet's `samples` (machine `busy`, `iowait` and `steal` shares; process CPU and RSS) with the rate. On Linux only: `iowait` and `steal` don't exist elsewhere.

| Pattern | Likely cause | Cheapest test that separates it | Needs root? |
|---|---|---|---|
| Slower, **work per CPU-second down**, CPU busy (saturated or not) | More work per unit: an added code path, retries, logging, a warm-up competing with the work | Rerun the cheap rung with each suspect change reverted; per-phase timers in the app | No. A CPU profile (`perf`, `py-spy`) is faster but often needs root |
| Slower, CPU **not** busy, iowait high | Disk-bound: more reads or writes per unit, or a slower disk | Per-process I/O counters (`/proc/<pid>/io`); compare bytes per unit | No |
| Slower, CPU and disk idle | Waiting: locks, sleeps, back-off, a slow dependency, a queue starved upstream | A thread dump or stack sample at two moments; the app's wait timers | Often no (language tools); `gdb` or `perf` may need it |
| Slower, `steal` high | A noisy neighbour on a virtual machine | Rerun at another time or on another host | No |
| Memory available falling, RSS rising | A leak or an unbounded cache; swapping slows everything | RSS against work done; a heap profile on the cheap rung | No |
| Rate falls steadily within one step | Growth-dependent cost: an index or tree growing, merges, compaction | Rate against `done` at two scales; the app's merge or compaction counters | No |

Report the row you matched and the numbers that put you there. If no row fits, say so; don't force one.

## The action table

Write it into `expectations.json` before the run. Each row names the trigger, the action and who authorised it:

| Trigger | Action | Authorised by | Notes |
|---|---|---|---|
| deadline | escalate | run owner | Decide with the continue-or-restart rule below |
| stall | stop | run owner | Stop means the agent stops the run; the watcher never kills anything |
| trend_drop | annotate | — | Starts attribution on the cheap rung in parallel |

**When a trigger fires that the table didn't foresee:**
- **Stop now** if a hard limit is projected to be breached, a known defect means the result can't be accepted, or what's still to learn is cheaper on a smaller rung.
- **Continue** if later steps give first-ever measurements no cheaper rung can.
- Either way, start attributing on the cheapest rung that reproduces it, now.

## Escalation message

One message, fixed format, numbered:

```text
<run> <trigger> at <UTC Z>: <value> against <expectation> (<evidence label>)
1. Likely cause: <class>, <resource-pattern row>, from <the numbers>
2. Decided: <continue|stop>, under <the table row, or the rule above>
3. Needed from you: <one decision, or "nothing">
4. Next check: <what, and when it reports>
```
