# Flaky tests

A flaky test both passes and fails on the same commit and the same conditions. Prove that before calling a test flaky: a test that fails every time on the new commit is a regression, not a flake.

## Telling a flake from a failure

1. Rerun the failing test alone, on the same commit, 10 to 20 times (or with the runner's repeat option). Note the pass/fail count.
2. Rerun it with the whole suite, the same number of times. A test that fails only with the suite depends on order or shared state.
3. Rerun it on the previous commit. If it flakes there too, the flake isn't this change's; say so, and don't hold the change on it.

The **flip rate** (how often a test changes result between consecutive runs on unchanged code) ranks flakes better than the failure rate does.

## Common causes and fixes

| Cause | Sign | Fix |
|---|---|---|
| **Time** | Off by one second, date boundaries, time zones | Pin the time the test checks to the clock the code uses; inject a clock |
| **Fixed sleeps or short deadlines** | Fails on slow or loaded runners (often Windows or macOS CI) | Wait for a condition with a deadline of at least 10 s; never a fixed sleep |
| **Ordering** | Fails only in the suite, or with a different seed | Isolate state; reset globals; don't depend on map or set order |
| **Concurrency** | Rare, timing-dependent, varies with core count | Make the race deterministic in the test (barriers, channels); fix the race if it's in the product |
| **Shared resources** | Ports, temp files, databases used by two tests | Use unique names; let the OS pick ports |
| **External services** | Network, DNS, third-party APIs | Fake them in unit tests; keep real ones to a few tagged tests |
| **Resource limits** | Memory, file handles, disk on CI | Measure; raise the limit or shrink the test |

If the test exposes a real product race, fix the product, not the test.

## Policy

- **Fix each flake once,** at its cause. A rerun only passes it to the next person.
- Skipping or quarantining a test is a project decision. Many projects forbid it; follow the project's rule and record the decision.
- Keep a short list of known flakes, with the fix in progress, so a failure can be matched in seconds.

## Tools

- **Detectors:** [flaky-tests-detection](https://pypi.org/project/flaky-tests-detection/) (Apache-2.0; flip rate with exponential weighting, from JUnit XML history; last release 2022).
- **Built into test runners:**
  - pytest: `pytest-rerunfailures`, `pytest-repeat`;
  - Rust: `cargo nextest` retries, which report flaky tests;
  - JavaScript: Playwright and Jest `--repeat-each` or retries.
- **Logs:** `digest.py` on a failing CI log gives the error templates and codes without reading the whole log.
