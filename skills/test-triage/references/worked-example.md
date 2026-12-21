# Worked example: a scale test that ran slow

This is a real incident, anonymised. The figures were **estimated from process start times, not measured**, so the replay below is synthetic, built from those estimates.

## What happened

- **The run:** a 40-hour import-and-index scale test on a dedicated 4-core machine. An agent on that machine ran it from a run sheet. Other agents, several hops away, would act on findings.
- **Two earlier problems:**
  - An earlier run stopped at hour 30 on an HTTP 503 from a cold search. Its error code wasn't recorded, and the run's clean-up deleted the server log.
  - The cause, a timeout on a cold column read, was found later by reading code.
- **The next run:** it used a build with three new changes. One indexing step ("drain") took about 5.3 h on about 3.9 busy cores, against 3.5 h on about 2.4 cores before.
  - The test agent noticed only at hour 14, about 7 hours after the slow step began, by working out a projection by hand. The projection said the run would probably hit its 40-hour limit.
  - The driver sampled only memory during that step, so there was no CPU or progress series to diagnose from.

## The same run with this skill

1. **Cheap rung first (rule 2).** If the slowdown shows at 10M too (not checked yet), the project's nightly 10M benchmark on the same commit, compared with `compare.py check`, would have shown the drain rate outside its band before the 40-hour run started. Even as `single-sample` evidence, that's enough to hold an expensive run.
2. **Instrumentation.** The driver appends a `progress` line every 5 minutes (`done` = searchable rows, `total` = stored rows), or `watch.py --progress-cmd` reads the stats endpoint the driver already polls. `--pidfile` follows the server across its restarts between steps.
3. **Watching.**
   - The expectations file lists every step with its expected time (from the 10M run scaled up), and the 40-hour deadline.
   - It also gives the drain an `efficiency` band from the earlier run (rows per CPU-second, from 3.5 h × 2.4 cores). The step was slow from its first minute, so its own early reference would have looked normal; only a band from before can show `efficiency_drop`.
   - In the replay, the drain at 0.6× its expected rate, with 25 hours of later steps, fires `deadline` within the first hour of the step (`test_watch.py`, `test_slow_step_fires_projection_within_an_hour`). The run is still young enough to choose freely.
4. **Attribution.**
   - The packet would show the machine's busy share near 1.0 (3.9 of 4 cores). Work per CPU-second would be down to about 40 % of before: 3.5 h × 2.4 cores against 5.3 h × 3.9 cores for the same rows.
   - The resource table's first row says more work per unit, not waiting and not disk. The cheapest separating test is the 10M rung with each of the three changes reverted, run in parallel with the long run.
5. **Continue or restart?**
   - The later steps (query load at scale, backup and restore) had never been measured at this size, so continuing gave first-ever numbers. The rule says continue, and attribute on the cheap rung.
   - An authority table written before the run, allowing "keep the store if the run ends at its deadline", would have meant nobody had to be asked. In the real run that permission was given part-way through.
6. **Evidence before clean-up.**
   - `digest.py` over the server log before the clean-up keeps `http: 503` and `error=search_timeout` without keeping any names.
   - That alone would have answered the earlier run's open question without a re-run.

## What it saves

- **Detection:** from about 7 hours to under 1 hour.
- **Agent time:** no hand projections.
- **Hops:** decisions were already in the table.
- **A re-run:** the earlier run's error code would have survived its clean-up.
