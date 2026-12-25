# Comparing runs

A comparison is only as good as its evidence. `compare.py` labels every verdict with what it rests on; say that label when you report it.

| Evidence | When | Method | Trust |
|---|---|---|---|
| `n>=5` | Five or more samples on each side | Median ratio and a seeded bootstrap 95 % interval; a change counts only if the whole interval is past `--min-effect` (default 5 %) | Good |
| `few-samples` | Two to four samples on a side | Ratio of medians against a wider band (`--few-effect`, default 15 %) | Weak: confirm before acting on it alone |
| `single-sample` | One run against history | As above | A lead, not a finding: pair it with a mechanism (the resource table) |
| `prior` | First run, against scaled smaller runs | Log-log fit | A hint; never gates |
| `cross-environment` | A different machine kind | Listed apart | Never gates |

## Rules

- **Compare like with like.** The baseline is the last k (default 5) accepted runs with the same fingerprint `id`. Different hardware gives different numbers; that's not a regression.
- **Read the context diff first:** the build, the config hash, the kernel and the runtime. A changed config explains more regressions than code does.
- **Measure noise once.** Run the same commit three to five times on the same machine. The spread is the smallest change you can see. Put it in the project's notes.
- **Avoid drift.** Comparing only with the previous run lets a slow series of small regressions become normal. The last k *accepted* runs resist that; review the history's trend now and then.
- **Repeat cheap rungs, not expensive ones.** For a 40-hour run, one sample is all you get: lean on in-run checks and on the cheap rung's repeats.
- **A gate is a band, not exit 0.** A benchmark that finishes green but 30 % slower must not let an expensive run start.

## Finding the change that caused it

1. List the commits between the last good and the first bad build.
2. Pick the cheapest rung that reproduces the difference outside its noise.
3. `git bisect run <script>`, where the script runs that rung, then `compare.py check` and exits 0 for good, 1 for bad, 125 to skip.

## Tools for mature histories (point to them; don't depend on them)

Checked on 2026-12-21:

| Tool | Licence | Use when |
|---|---|---|
| [Apache Otava](https://github.com/apache/otava) (formerly Hunter) | Apache-2.0 | Change-point detection over a long run history in CSV or JSON |
| [signal-processing-algorithms](https://github.com/mongodb/signal-processing-algorithms) | Apache-2.0 | E-Divisive change points, from MongoDB's performance CI |
| [ruptures](https://github.com/deepcharles/ruptures) | BSD-2 | Change-point detection library |
| [Bencher](https://github.com/bencherdev/bencher) | Apache-2.0 or MIT (some proprietary parts) | A hosted or self-hosted continuous benchmarking service |
| [github-action-benchmark](https://github.com/benchmark-action/github-action-benchmark) | MIT | A GitHub Action comparing with the previous result (a ratio threshold; no statistics) |

Use one of these once a project has 20 or more runs of history in one place.
