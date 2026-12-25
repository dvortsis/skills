# Waking and reporting

The point of the watcher is that no agent spends tokens while a run is healthy. That only works if the agent truly waits on the watcher's exit instead of checking in.

## Waiting, by agent host

| Host | How to wait |
|---|---|
| **Claude Code** | Start `watch.py` as a background command. The session is woken when it exits, and reads `packet.json` then. In a session that must stay responsive, a background command with a timeout up to the host's limit is enough; on timeout, restart it with the same `--out`. It resumes from `state.json` when the expectations' `run` is the same: fired triggers stay fired and the step's early reference is kept, so nothing needs acknowledging. |
| **Codex and other CLIs without background wake-ups** | Run `watch.py --max-wait <seconds>` as a blocking call. Exit 40 means "nothing yet": run it again. Each call costs one short turn, not a check of the run. |
| **Scheduled checks** (cron, CI schedules, a host's scheduled tasks) | Read only `status.json`: its `updated` age and `state`. Do nothing else unless the state changed or the age is stale. |
| **Several agents on one run** | One watcher. Others read `status.json`; nobody re-runs the checks. |

- **Several watchers** on the same input are fine. They don't change the run, and each writes to its own `--out`.
- **A stale `status.json`** (no update for a few intervals) means the watcher or the host died. Treat it as escalate.

## What to read, in order

1. `status.json` (one screen): the state, the step, done of total, the rate, the projected end, and the annotations.
2. `packet.json` on exit: the trigger, the value against the expectation, the last samples and the fingerprint.
3. `digest.py` output for the run's log.
4. Raw log lines, only for a stated need, and only around the template you need.

## Reporting

- **One message per decision,** in the fixed format in [triggers-and-actions.md](triggers-and-actions.md#escalation-message).
- **Lead with what changed;** leave out what didn't.
- **Use numbers with units,** and the evidence label from `compare.py`.
- **No progress reports while the run is healthy.** `status.json` is the progress report.
- **Never paste raw logs** into a message; paste the digest's lines.

## Overhead

- `status.json` records `watcher_cpu_s` and `probe_s` (time spent in the progress command and process scans).
- Keep the watcher under about 1 % of a core. The default interval is 60 s; don't go below 10 s.
- On a run that is itself the measurement, record that the watcher ran, in the run record's notes.
