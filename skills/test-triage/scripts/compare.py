#!/usr/bin/env python3
"""Compare a run's metrics with its accepted history, or with priors on a first run.

  compare.py check RUN.json --history DIR          against the last k accepted runs on the same kind of machine
  compare.py check RUN.json --first-run --priors P  no history yet: against priors scaled from smaller runs
  compare.py accept RUN.json --history DIR --by WHO add a valid run to the history

check exits 1 when a gating metric is worse; 3 when none is worse but a gating metric has no
baseline on this kind of machine (gate_unchecked: the gate wasn't applied, so a pass isn't
shown); 0 when every gating metric was checked and none is worse; 2 on bad input, including a
--history folder that doesn't exist. A first run (--first-run) never gates. Verdicts say how
much evidence they rest on: `n>=5` (median and a bootstrap 95 % interval), `few-samples`,
`single-sample`, or `prior` (first run; never gates). Runs on a different machine kind
(fingerprint id) are listed apart as cross-environment and never gate.

Record and priors formats: references/run-record.md. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as c  # noqa: E402


def values(m: dict) -> list[float]:
    if "samples" in m and m["samples"]:
        return [float(v) for v in m["samples"]]
    return [float(m["value"])] if m.get("value") is not None else []


def load_history(folder: Path) -> list[dict]:
    out = []
    for f in sorted(folder.glob("*.json")):
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(r, dict) and r.get("accepted"):
            out.append(r)
    return sorted(out, key=lambda r: r.get("ts", ""))


def fp_id(r: dict):
    return (r.get("fingerprint") or {}).get("id")


def bootstrap_ratio(run: list[float], base: list[float], iters=2000, seed=20260101) -> tuple[float, float]:
    rnd = random.Random(seed)
    ratios = []
    for _ in range(iters):
        a = statistics.median(rnd.choices(run, k=len(run)))
        b = statistics.median(rnd.choices(base, k=len(base)))
        if b:
            ratios.append(a / b)
    ratios.sort()
    return ratios[int(0.025 * len(ratios))], ratios[int(0.975 * len(ratios)) - 1]


def verdict(ratio: float, better: str, effect: float) -> str:
    if better == "lower":
        return "worse" if ratio > 1 + effect else "better" if ratio < 1 - effect else "same"
    return "worse" if ratio < 1 - effect else "better" if ratio > 1 + effect else "same"


def compare_metric(name, m, base_vals, min_effect, few_effect) -> dict:
    run = values(m)
    better = m.get("better", "lower")
    row = {"metric": name, "unit": m.get("unit"), "better": better, "gate": bool(m.get("gate")),
           "run": statistics.median(run) if run else None,
           "baseline": statistics.median(base_vals) if base_vals else None,
           "n_run": len(run), "n_base": len(base_vals)}
    if not run or not base_vals or not row["baseline"]:
        row.update(verdict="no-baseline", evidence="none")
        return row
    ratio = row["run"] / row["baseline"]
    row["ratio"] = round(ratio, 4)
    if len(run) >= 5 and len(base_vals) >= 5:
        lo, hi = bootstrap_ratio(run, base_vals)
        row["ci95"] = [round(lo, 4), round(hi, 4)]
        row["evidence"] = "n>=5"
        worse_lo = (lo > 1 + min_effect) if better == "lower" else (hi < 1 - min_effect)
        better_hi = (hi < 1 - min_effect) if better == "lower" else (lo > 1 + min_effect)
        row["verdict"] = "worse" if worse_lo else "better" if better_hi else "same"
    else:
        row["evidence"] = "single-sample" if len(run) == 1 else "few-samples"
        row["verdict"] = verdict(ratio, better, few_effect)
    return row


def context_diff(run: dict, base: dict | None) -> dict:
    if not base:
        return {}
    diff = {}
    for key in ("build", "config_hash"):
        if run.get(key) != base.get(key):
            diff[key] = {"run": run.get(key), "baseline": base.get(key)}
    rc, bc = (run.get("fingerprint") or {}).get("context", {}), (base.get("fingerprint") or {}).get("context", {})
    for k in sorted(set(rc) | set(bc)):
        if rc.get(k) != bc.get(k):
            diff[f"context.{k}"] = {"run": rc.get(k), "baseline": bc.get(k)}
    return diff


def check(run: dict, history: list[dict], *, k=5, min_effect=0.05, few_effect=0.15) -> dict:
    same = [r for r in history if fp_id(r) == fp_id(run)][-k:]
    other = [r for r in history if fp_id(r) != fp_id(run)][-k:]
    rows, cross = [], []
    for name, m in (run.get("metrics") or {}).items():
        base = [v for r in same for v in values((r.get("metrics") or {}).get(name, {}))]
        rows.append(compare_metric(name, m, base, min_effect, few_effect))
        ob = [v for r in other for v in values((r.get("metrics") or {}).get(name, {}))]
        if ob:
            cr = compare_metric(name, m, ob, min_effect, few_effect)
            cr["gate"] = False
            cr["evidence"] = "cross-environment"
            cross.append(cr)
    return {"mode": "history", "baseline_runs": len(same), "rows": rows, "cross_environment": cross,
            "context_diff": context_diff(run, same[-1] if same else None),
            "gate_failed": any(r["gate"] and r["verdict"] == "worse" for r in rows),
            "gate_unchecked": [r["metric"] for r in rows if r["gate"] and r["verdict"] == "no-baseline"]}


def predict(points: list[dict], target: float, scaling: str) -> float | None:
    pts = [(float(p["scale"]), float(p["value"])) for p in points if p.get("scale") and p.get("value")]
    if not pts:
        return None
    if len(pts) == 1:
        s, v = pts[0]
        return v * target / s if scaling == "linear" else v
    xs = [math.log(s) for s, _ in pts]
    ys = [math.log(v) for _, v in pts]
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx else 0.0
    return math.exp(my + slope * (math.log(target) - mx))


def first_run(run: dict, priors: dict, *, few_effect=0.15) -> dict:
    target = float(priors["target_scale"])
    rows = []
    for name, m in (run.get("metrics") or {}).items():
        p = (priors.get("metrics") or {}).get(name)
        run_vals = values(m)
        row = {"metric": name, "unit": m.get("unit"), "better": m.get("better", "lower"), "gate": False,
               "run": statistics.median(run_vals) if run_vals else None, "evidence": "prior"}
        pred = predict(p.get("points", []), target, p.get("scaling", "constant")) if p else None
        row["baseline"] = round(pred, 6) if pred else None
        if pred and row["run"] is not None:
            row["ratio"] = round(row["run"] / pred, 4)
            row["verdict"] = verdict(row["ratio"], row["better"], few_effect)
        else:
            row["verdict"] = "no-prior"
        rows.append(row)
    return {"mode": "first-run", "baseline_runs": 0, "rows": rows, "cross_environment": [],
            "context_diff": {}, "gate_failed": False, "gate_unchecked": []}


def render(res: dict) -> str:
    out = [f"mode {res['mode']}, baseline runs {res['baseline_runs']}, gate failed: {res['gate_failed']}"
           + (f", gate unchecked: {', '.join(res['gate_unchecked'])}" if res["gate_unchecked"] else "")]
    out.append("metric | run | baseline | ratio | verdict | evidence | gate")
    for r in res["rows"] + res["cross_environment"]:
        ci = f" ci95 {r['ci95']}" if "ci95" in r else ""
        out.append(f"{r['metric']} | {r.get('run')} | {r.get('baseline')} | {r.get('ratio', '-')}{ci} | "
                   f"{r['verdict']} | {r['evidence']} | {'yes' if r['gate'] else 'no'}")
    for k, v in res["context_diff"].items():
        out.append(f"differs: {k}: run {v['run']} vs baseline {v['baseline']}")
    return "\n".join(out)


def accept(run_path: Path, history: Path, by: str, cross_env: bool) -> int:
    run = json.loads(run_path.read_text(encoding="utf-8"))
    hist = load_history(history) if history.exists() else []
    if hist and not cross_env and fp_id(hist[-1]) != fp_id(run):
        print("accept: this run's machine kind differs from the history's; pass --cross-env to add it anyway",
              file=sys.stderr)
        return 2
    run["accepted"] = True
    run["accepted_by"] = by
    run["accepted_at"] = c.utc_now()
    stamp = (run.get("ts") or run["accepted_at"]).replace(":", "").replace("-", "")
    name = f"{stamp}-{run.get('run', 'run')}.json".replace("/", "_").replace("\\", "_")
    c.write_json_atomic(history / name, run)
    print(f"accepted into {history.name}/{name}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ck = sub.add_parser("check")
    ck.add_argument("run")
    ck.add_argument("--history")
    ck.add_argument("--first-run", action="store_true")
    ck.add_argument("--priors")
    ck.add_argument("--k", type=int, default=5, help="accepted runs to compare with")
    ck.add_argument("--min-effect", type=float, default=0.05, help="smallest change that counts, with n>=5")
    ck.add_argument("--few-effect", type=float, default=0.15, help="smallest change that counts, with fewer samples")
    ck.add_argument("--json", action="store_true")
    ac = sub.add_parser("accept")
    ac.add_argument("run")
    ac.add_argument("--history", required=True)
    ac.add_argument("--by", required=True, help="who accepted it (a role, not a personal name)")
    ac.add_argument("--cross-env", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "accept":
            return accept(Path(a.run), Path(a.history), a.by, a.cross_env)
        run = json.loads(Path(a.run).read_text(encoding="utf-8"))
        if a.first_run:
            if not a.priors:
                ap.error("--first-run needs --priors")
            res = first_run(run, json.loads(Path(a.priors).read_text(encoding="utf-8")), few_effect=a.few_effect)
        else:
            if not a.history:
                ap.error("check needs --history, or --first-run with --priors")
            if not Path(a.history).is_dir():
                raise OSError(f"no history folder: {a.history}")
            res = check(run, load_history(Path(a.history)), k=a.k, min_effect=a.min_effect,
                        few_effect=a.few_effect)
    except (OSError, ValueError, KeyError) as e:
        print(f"compare: bad input: {e}", file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2) if a.json else render(res))
    return 1 if res["gate_failed"] else 3 if res["gate_unchecked"] else 0


if __name__ == "__main__":
    sys.exit(main())
