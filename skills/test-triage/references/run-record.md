# Run record formats

Four small files, all JSON. Times are UTC with a `Z` suffix. None of them may hold a hostname, user name, address, secret or user content.

## 1. Event lines (the run writes them)

One JSON object per line, appended by the test or its driver. Any language can write them. `watch.py --events` reads them; unknown keys are ignored.

```json
{"ts": "2026-01-01T10:00:00Z", "kind": "progress", "step": "drain", "done": 1250000, "total": 29000000, "cpu_s": 8123.4}
{"ts": "2026-01-01T10:00:07Z", "kind": "error", "step": "drain", "code": "search_timeout"}
{"ts": "2026-01-01T15:12:00Z", "kind": "done", "step": "drain", "done": 29000000, "total": 29000000}
```

| Key | Meaning |
|---|---|
| `kind` | `progress` (default), `sample`, `mark`, `error`, `done` (the whole run finished), `failed` (the run failed; add `code`) |
| `step` | The step's name, as in `expectations.json`. A new name starts a new step. |
| `done`, `total` | Work units: rows, requests, files, tests. `total` may be omitted when unknown. |
| `cpu_s` | Cumulative CPU seconds of the work under test, when the run knows it. Otherwise give `watch.py` a pid. |
| `code` | An error label (an identifier such as `search_timeout`), never a message with user content. |

- **Write a `progress` line at least every few minutes,** and always at a step's start and end. Fewer lines mean a later, weaker signal.
- **Flush each line.** The watcher only reads lines that end in a newline.
- **Can't change the run?**
  - `watch.py --log run.log --progress-regex 'stored (?P<done>\d+) of (?P<total>\d+)'` reads progress from an existing log.
  - `watch.py --progress-cmd <argv>` runs a command each interval. It must print a number or `{"done": n, "total": n, "step": "..."}`. Only `step`, `done`, `total`, `cpu_s`, `status` and `code` are kept, as numbers or identifier-like words; anything else it prints is dropped. The command runs without a shell, has a timeout (`--progress-timeout`), and its own time is recorded as `probe_s`. Keep it cheap: a `count(*)` over a huge table perturbs the run it measures.

## 2. `expectations.json` (the run contract, written before the run)

```json
{
  "run": "import-50m",
  "deadline": "2026-01-02T16:00:00Z",
  "deadline_margin": 0.1,
  "steps": [
    {"name": "write", "expected_s": 25200, "budget_s": 43200, "source": "10M run x 5"},
    {"name": "drain", "expected_s": 12600, "budget_s": 43200, "rate": [1800, null], "source": "10M rate"},
    {"name": "load",  "expected_s": 5400}
  ],
  "limits": {"disk_path": "/data", "disk_free_min_bytes": 80000000000, "rss_max_bytes": 1073741824},
  "stall_s": 1800, "trend_drop": 0.3, "efficiency_drop": 0.3, "hysteresis": 3,
  "actions": {
    "deadline":  {"do": "escalate", "authorised_by": "run owner"},
    "stall":     {"do": "stop", "authorised_by": "run owner"},
    "trend_drop": {"do": "annotate"}
  }
}
```

| Key | Default | Meaning |
|---|---|---|
| `steps` | none | Ordered. `expected_s` feeds the projection for steps not yet started (`budget_s` stands in when it's missing; with neither, `status.json` shows `projection_partial`); `budget_s` is the step's limit and the ETA fallback when `total` is unknown; `rate` is a `[low, high]` band (either may be `null`); `efficiency` may be `[work per CPU-second, null]`. Always say where each number came from. |
| `deadline` | none | The run's hard end. Without it the projection rule is inactive. |
| `deadline_margin` | 0.1 | Fire when the projected end passes the deadline less this share of the run's length. |
| `stall_s` | 1800 | Input keeps arriving but `done` hasn't moved for this long. |
| `trend_drop` | 0.3 | Fire when the recent rate falls below (1 − x) of the step's own early rate (its first 10 % of work, or its first 6 progress changes, which also covers a watcher started mid-step). |
| `efficiency_drop` | 0.3 | The same, for work per CPU-second. |
| `window_s` | 600 | The recent window for `trend_drop` and `efficiency_drop`: at least this long, and at least 3 typical gaps between progress changes. Shorten it for steps under an hour. |
| `hysteresis` | 3 | A rate condition must hold for this many new progress samples in a row; disk and memory limits count checks. A sample is kept only when `done` changes, so a source that reports every few minutes isn't read as a run that keeps stopping. Each trigger fires once per step. |
| `actions` | see below | `do` is `stop`, `escalate` or `annotate`; `authorised_by` names a role. |

**Default actions:**
- `escalate`: `deadline`, `stall`, `disk_low`, `rss_high`, `run_failed`.
- `annotate`: `trend_drop`, `efficiency_drop`, `rate_low`, `rate_high`, `error`, `unknown_step` (an event names a step that isn't in `steps`).

On a first run, keep everything but hard-limit triggers on `annotate` (see first-run.md).

## 3. Run record (for `compare.py`)

```json
{
  "schema": 1, "run": "import-50m", "ts": "2026-01-02T15:00:00Z",
  "build": {"commit": "<40 hex>", "dirty": false},
  "config_hash": "<sha256 of the config the run used>",
  "fingerprint": {"os": "Linux", "arch": "x86_64", "cpu": "<model>", "cores": 4, "mem_gib": 16, "id": "<12 hex>",
                  "context": {"kernel": "6.8", "python": "3.12"}},
  "accepted": false,
  "metrics": {
    "drain_rate": {"value": 1523.4, "unit": "rows/s", "better": "higher", "gate": true},
    "p95_ms": {"samples": [21.0, 22.4, 20.9, 23.1, 21.7], "unit": "ms", "better": "lower", "gate": true}
  }
}
```

- `value` or `samples` (repeats).
- `better` is `higher` or `lower`. Without it a comparison can't say "worse".
- `gate: true` makes `compare.py check` exit 1 when the metric is worse, and exit 3 when it has no baseline on this kind of machine (the gate wasn't applied).
- **Fingerprint:**
  - Get it from `python -c "import sys; sys.path.insert(0, 'scripts'); import _common, json; print(json.dumps(_common.fingerprint()))"`.
  - `id` hashes only the coarse fields (OS, architecture, CPU model, cores, memory in GiB), so the same kind of machine compares. `context` holds finer versions for the context diff.
  - It never holds a hostname, user or address.
- **History** is a folder of accepted records. `compare.py accept` adds one with `accepted_by` (a role) and `accepted_at`; it refuses a different machine kind unless `--cross-env`.

## 4. Priors (first run only)

```json
{"target_scale": 50000000,
 "metrics": {"drain_rate": {"points": [{"scale": 1000000, "value": 5600}, {"scale": 10000000, "value": 5524}]},
             "store_bytes": {"points": [{"scale": 10000000, "value": 23000000000}], "scaling": "linear"}}}
```

- With two or more scales, `compare.py check --first-run --priors` fits a line in log-log space.
- With one scale it holds the value (`"scaling": "constant"`, the default) or scales it in proportion (`"linear"`).
- Results are labelled `prior` and never gate.

## Privacy

Every file here holds numbers, labels and coarse machine facts only. Error `code`s are identifiers, not messages. If a run must log user content, keep that log on the machine and use `digest.py` on it.
