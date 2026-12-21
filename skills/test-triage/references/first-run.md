# First runs: no baseline yet

A first run has no "last time" to compare with. Most problems can still be caught. The first run's other job is to *produce* the baseline, so record everything.

## Checks that need no history

`watch.py` applies all of these by itself; the expectations file only tunes them.

| Check | What it catches | Notes |
|---|---|---|
| **Projection to the deadline** | A step that is slower than planned, while the run is still young | The current step's ETA plus `expected_s` of every later step, against the deadline less a margin. The headline early warning. Needs a `deadline` and, ideally, `total`. |
| **Stall** | A hang, a deadlock, a lost worker | Input still arrives but `done` doesn't move. No input at all is the heartbeat (exit 20). |
| **In-step trend** | Degradation inside a step: growing indexes, merge pressure, leaks | The recent rate against the step's own first 10 % of work. |
| **Efficiency** | Extra or wasted work per unit | Work per CPU-second against the step's own early value. Needs `cpu_s` in the events, or a pid. |
| **Errors and retries** | Anything that should be zero | Any `error` event, counted by code. |
| **Resource ceilings** | Disk running out, memory growing | `limits` in the expectations file. |

## Expectations without history

Write each number with its source. Prefer, in this order:

1. **Written limits:** service-level objectives, budgets, owner-set lines. They need no history.
2. **Smaller runs of the same thing:** a 1/10 or 1/50 scale run on the same commit and machine. Scale it with `compare.py check --first-run --priors` (log-log fit). Treat the result as a hint: costs may not scale smoothly (caches, merges and memory limits change with size).
3. **A calibration slice:** the start of each step of this run (its first 10 % of work, or its first 6 progress changes). `watch.py` uses it automatically as the reference for trend and efficiency. A step that is slow from its first minute looks normal against its own start, so give it an `efficiency` or `rate` band from any earlier run you have.
4. **First principles:** bytes to move over measured bandwidth; work units over measured per-unit cost.

## A quick machine check before a long run

A sick or busy machine wastes the whole run. Before starting, spend a minute on:
- **Free disk and memory:** against what the run needs.
- **Other load:** `uptime`'s load average should be near zero on a dedicated machine.
- **A small CPU and disk timing,** compared with the machine's specification or its last check. For example, write and read back a 1 GB file, and time a fixed CPU loop.

Write what you found into the run record's notes. A machine that is far off its usual numbers is a reason to stop before starting.

## Settings for a first run

- Keep every rule except hard-limit breaches (deadline, disk, memory) on `annotate`. Priors can be badly off, and a stop on a guess wastes the run.
- Use a generous `deadline_margin` (0.1 to 0.2).
- After the run, if it was valid, `compare.py accept` it. The second run then compares against real numbers with a known noise level.
