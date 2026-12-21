#!/usr/bin/env python3
"""Reduce a log or CI output to masked templates, counts and codes.

Read a digest instead of the raw log: it costs far fewer tokens. Take one before any
clean-up that deletes logs: it keeps the evidence without keeping the content.

How a line is reduced:
1. Every term in --terms is masked first, so no later step can copy one out.
2. Codes are pulled out before the shapes are masked: `HTTP/x.y NNN`, `status=NNN`,
   `exit code N`, and the value of any allowlisted key (error, code, kind, reason, status,
   level, ... and --keep-key) when the value looks like an identifier.
3. Shapes are masked: e-mail addresses, URLs, IPv4 and IPv6 addresses, paths, hex and base64
   runs, hostnames, quoted strings and numbers.
4. Lines are clustered Drain-style (same token count, at least half the tokens equal);
   tokens that vary between lines of a cluster become <*>.
5. A template shows its words only when it has a <*> (its varying parts are masked) or came
   from at least 5 lines. Any other template is shown as its shape: words that don't appear
   in a shown template become <w>, unless --show-rare is given after a review. A line that
   repeats a few times verbatim is as identifying as a line seen once.

The level is the line's own level word (TRACE, DEBUG, INFO, WARN, ERROR, FATAL, in capitals,
or level=...) when it has one; otherwise words such as error, failed or panic decide, but
"0 failed" and "0 errors" don't count.

No raw line is printed. A digest is masked, not scrubbed: review it before it leaves the
machine. Standard library only. Exit 0, or 2 when the input can't be read.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter

KEEP_KEYS = frozenset({"error", "err", "error_code", "errno", "code", "kind", "reason", "status", "level"})
IDENT = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,63}")
HEXLIKE = re.compile(r"[0-9a-f]{8,}", re.I)
LEVEL_RE = re.compile(
    r"\b(fatal|panic(?:ked)?|critical|error|err|fail(?:ed|ure|s)?|warn(?:ing)?)\b", re.I
)
EXPLICIT_LEVEL = re.compile(r"\b(TRACE|DEBUG|INFO|WARN(?:ING)?|ERROR|FATAL|CRITICAL|PANIC)\b")
LEVEL_KV = re.compile(r"\blevel\s*[=:]\s*[\"']?([A-Za-z]+)", re.I)
ZERO_COUNT = re.compile(r"\b0\s+(?:failed|failures?|errors?|warnings?)\b", re.I)
LEVEL_WORDS = frozenset({"TRACE", "DEBUG", "INFO", "WARN", "WARNING", "ERROR", "FATAL", "CRITICAL", "PANIC"})
SHOW_MIN_COUNT = 5
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
TS = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?")
KV = re.compile(
    r"""(?P<q1>["']?)(?P<key>[A-Za-z_][A-Za-z0-9_.-]{0,40})(?P=q1)\s*[=:]\s*"""
    r"""(?:(?P<q2>["'])(?P<qval>[^"'\n]{0,200})(?P=q2)|(?P<val>[^\s,;)}\]"']{1,200}))"""
)
CODE_PATTERNS = [
    ("http", re.compile(r"\bHTTP/\d(?:\.\d)?\"?\s+([1-5]\d\d)\b")),
    ("http", re.compile(r"\bHTTP\s+([1-5]\d\d)\b")),
    ("http", re.compile(r"\bstatus(?:_code)?\s*[=:]\s*\"?([1-5]\d\d)\b", re.I)),
    ("exit", re.compile(r"\bexit(?:ed)?(?:\s+with)?\s+(?:code|status)\s*[=:]?\s*(-?\d{1,3})\b", re.I)),
    ("exit", re.compile(r"\bexit\s+(?:code|status)?\s*[=:]\s*(-?\d{1,3})\b", re.I)),
]
MASKS = [
    (re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b"), "<email>"),
    (re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.I), "<url>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b"), "<ip>"),
    # IPv6, full or compressed (fe80::1ff:fe23:4567:890a, ::1), with an optional zone; a
    # compressed form needs "::", a full one seven colons, so times such as 12:30:45 are left
    (re.compile(r"(?<![\w:])(?=[0-9a-f:]*::|(?:[0-9a-f]{1,4}:){7})(?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{0,4}"
                r"(?:%[\w.]+)?(?![\w:])", re.I), "<ip>"),
    (re.compile(r"(?:[A-Za-z]:)?(?:[\\/][\w.@+~-]+){2,}[\\/]?"), "<path>"),
    (re.compile(r"\b[0-9a-f]{8,}\b", re.I), "<hex>"),
    (re.compile(r"\b[A-Za-z0-9+/_-]{24,}={0,2}"), "<b64>"),
    (re.compile(r"\b(?:[a-z0-9-]+\.)+(?:com|net|org|io|dev|local|lan|internal|home|arpa|[a-z]{2})\b", re.I),
     "<host>"),
    (re.compile(r"\"[^\"\n]*\"|'[^'\n]*'|`[^`\n]*`"), "<str>"),
    (re.compile(r"(?<![A-Za-z_<])[-+]?\d+(?:[.,]\d+)*(?:[eE][-+]?\d+)?"), "<n>"),
]
PLACEHOLDER = re.compile(r"^<[a-z0-9*]+>$")
SLOT = re.compile(r"\x00([a-z]+)\x00")
MAX_CLUSTERS_PER_LENGTH = 500


def load_terms(path):
    if not path:
        return None
    with open(path, encoding="utf-8") as f:
        terms = {t.strip() for t in f if t.strip() and not t.lstrip().startswith("#")}
    if not terms:
        return None
    return re.compile("|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)), re.I)


def _rank_word(w: str) -> str | None:
    w = w.lower()
    if w in ("trace", "debug", "info", "notice"):
        return "INFO"
    if w.startswith(("fatal", "panic", "critical", "crit", "emerg", "alert")):
        return "FATAL"
    if w.startswith("warn"):
        return "WARN"
    if w.startswith(("err", "fail")):
        return "ERROR"
    return None


def level_of(line: str) -> str:
    """The line's own level word wins; failing that, the first word that sounds like trouble."""
    m = LEVEL_KV.search(line) or EXPLICIT_LEVEL.search(line)
    if m and _rank_word(m.group(1)):
        return _rank_word(m.group(1))
    m = LEVEL_RE.search(ZERO_COUNT.sub(" ", line))
    if not m:
        return "INFO"
    w = m.group(1).lower()
    if w.startswith(("fatal", "panic", "critical")):
        return "FATAL"
    return "WARN" if w.startswith("warn") else "ERROR"


def extract_codes(line: str, keep_keys, terms=None) -> list[tuple[str, str]]:
    """Codes found in the line before its shapes are masked (its terms already are)."""
    found = []
    for kind, rx in CODE_PATTERNS:
        found.extend((kind, c) for c in rx.findall(line))
    for m in KV.finditer(line):
        key = m.group("key").lower()
        value = m.group("qval") if m.group("q2") else m.group("val")
        if key in keep_keys and value and IDENT.fullmatch(value) and not HEXLIKE.fullmatch(value):
            found.append(("kept", f"{key}={value}"))
    if terms is not None:
        found = [(k, v) for k, v in found if not terms.search(v)]
    return found


def _letters(i: int) -> str:
    """0 -> a, 25 -> z, 26 -> ba: a slot name with no digits, so number masking can't touch it."""
    out = ""
    while True:
        out = chr(97 + i % 26) + out
        i //= 26
        if not i:
            return out


def _index(s: str) -> int:
    n = 0
    for ch in s:
        n = n * 26 + ord(ch) - 97
    return n


def mask(line: str, keep_keys, terms=None) -> str:
    """Mask terms and shapes; keep allowlisted identifier values in place."""
    if terms is not None:
        line = terms.sub("<term>", line)
    slots: list[str] = []

    def protect(m: re.Match) -> str:
        key = m.group("key")
        value = m.group("qval") if m.group("q2") else m.group("val")
        if key.lower() in keep_keys and value and IDENT.fullmatch(value) and not HEXLIKE.fullmatch(value):
            slots.append(f"{key}={value}")
            return f"\x00{_letters(len(slots) - 1)}\x00"
        return m.group(0)

    line = KV.sub(protect, line)
    for rx, repl in MASKS:
        line = rx.sub(repl, line)
    return SLOT.sub(lambda m: slots[_index(m.group(1))], line)


class Cluster:
    __slots__ = ("tokens", "count", "level", "first", "last", "id")

    def __init__(self, cid, tokens, level, ts):
        self.id, self.tokens, self.count, self.level = cid, list(tokens), 0, level
        self.first = self.last = ts

    def similarity(self, tokens) -> float:
        same = sum(1 for a, b in zip(self.tokens, tokens) if a == b or a == "<*>")
        return same / len(tokens)

    def merge(self, tokens) -> None:
        for i, (a, b) in enumerate(zip(self.tokens, tokens)):
            if a != b:
                self.tokens[i] = "<*>"


RANK = {"FATAL": 0, "ERROR": 1, "WARN": 2, "INFO": 3}


def digest(lines, *, keep_keys=KEEP_KEYS, terms=None, max_templates=50, tail=20,
           show_rare=False) -> dict:
    buckets: dict[int, list[Cluster]] = {}
    clusters: list[Cluster] = []
    codes = {"http": Counter(), "exit": Counter(), "kept": Counter()}
    levels = Counter()
    recent: list[int] = []
    total = overflow = 0
    for raw in lines:
        total += 1
        line = ANSI.sub("", raw.rstrip("\r\n"))
        if not line.strip():
            continue
        m = TS.search(line)
        ts = m.group(0) if m else None
        if m:
            line = line[:m.start()] + " " + line[m.end():]
        if terms is not None:
            line = terms.sub("<term>", line)
        for kind, value in extract_codes(line, keep_keys, terms):
            codes[kind][value] += 1
        lv = level_of(line)
        levels[lv] += 1
        tokens = mask(line, keep_keys).split()[:80]
        if not tokens:
            continue
        bucket = buckets.setdefault(len(tokens), [])
        best, score = None, 0.0
        for c in bucket:
            s = c.similarity(tokens)
            if s > score:
                best, score = c, s
        if best is None or score < 0.5:
            if len(bucket) >= MAX_CLUSTERS_PER_LENGTH:
                overflow += 1
                continue
            best = Cluster(len(clusters), tokens, lv, ts)
            bucket.append(best)
            clusters.append(best)
        else:
            best.merge(tokens)
        best.count += 1
        if RANK[lv] < RANK[best.level]:
            best.level = lv
        if ts:
            best.first = best.first or ts
            best.last = ts
        if lv != "INFO":
            recent.append(best.id)
            if len(recent) > tail * 8:
                del recent[: len(recent) - tail * 8]

    def open_words(c: Cluster) -> bool:
        return show_rare or c.count >= SHOW_MIN_COUNT or "<*>" in c.tokens

    vocab = {t for c in clusters if open_words(c) for t in c.tokens if not PLACEHOLDER.match(t)}

    def text(c: Cluster) -> str:
        toks = c.tokens
        if not open_words(c):
            toks = [t if PLACEHOLDER.match(t) or t in LEVEL_WORDS
                    or "=" in t and t.split("=", 1)[0].lower() in keep_keys
                    or t in vocab or not re.search(r"[A-Za-z]", t) else "<w>" for t in toks]
        return " ".join(toks)[:300]

    ranked = sorted(clusters, key=lambda c: (RANK[c.level], -c.count))
    shown = ranked[:max_templates]
    last: list[int] = []
    for cid in reversed(recent):
        if cid not in last:
            last.append(cid)
        if len(last) >= tail:
            break
    last.reverse()
    rare = sum(1 for c in clusters if not open_words(c))
    return {
        "lines": total,
        "templates_total": len(clusters),
        "levels": dict(levels),
        "codes": {k: dict(v.most_common(20)) for k, v in codes.items() if v},
        "templates": [{"template": text(c), "count": c.count, "level": c.level,
                       "first": c.first, "last": c.last} for c in shown],
        "last_warn_or_worse": [text(clusters[i]) for i in last],
        "masked": {"rare_templates_as_shape": rare},
        "dropped": {
            "templates": len(clusters) - len(shown),
            "lines": sum(c.count for c in ranked[max_templates:]) + overflow,
        },
    }


def render(d: dict) -> str:
    out = [f"lines {d['lines']}, templates {d['templates_total']}, levels "
           + ", ".join(f"{k} {v}" for k, v in sorted(d["levels"].items()))]
    for kind, counts in d["codes"].items():
        out.append(f"{kind}: " + ", ".join(f"{k} x{v}" for k, v in counts.items()))
    out.append("count level first -> last | template")
    for e in d["templates"]:
        out.append(f"{e['count']:>5} {e['level']:<5} {e['first'] or '-'} -> {e['last'] or '-'} | {e['template']}")
    if d["last_warn_or_worse"]:
        out.append("last warn-or-worse templates, oldest first:")
        out.extend(f"  {t}" for t in d["last_warn_or_worse"])
    out.append(f"masked: {d['masked']['rare_templates_as_shape']} rare templates shown as shape; "
               f"dropped: {d['dropped']['templates']} templates, {d['dropped']['lines']} lines")
    return "\n".join(out)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("log", help="log file, or - for standard input")
    p.add_argument("--max-templates", type=int, default=50)
    p.add_argument("--tail", type=int, default=20, help="last distinct warn-or-worse templates to list")
    p.add_argument("--keep-key", action="append", default=[], help="another key whose identifier value is kept")
    p.add_argument("--terms", help="file of project terms to mask, one per line")
    p.add_argument("--show-rare", "--show-singletons", dest="show_rare", action="store_true",
                   help="show the words of rare templates too (only after someone has reviewed them)")
    p.add_argument("--json", action="store_true", help="print JSON instead of a table")
    a = p.parse_args(argv)
    keep = KEEP_KEYS | {k.lower() for k in a.keep_key}
    try:
        terms = load_terms(a.terms)
        if a.log == "-":
            d = digest(sys.stdin, keep_keys=keep, terms=terms, max_templates=a.max_templates,
                       tail=a.tail, show_rare=a.show_rare)
        else:
            with open(a.log, encoding="utf-8", errors="replace") as f:
                d = digest(f, keep_keys=keep, terms=terms, max_templates=a.max_templates,
                           tail=a.tail, show_rare=a.show_rare)
    except OSError as e:
        print(f"digest: can't read input: {e.strerror}", file=sys.stderr)
        return 2
    print(json.dumps(d, indent=2) if a.json else render(d))
    return 0


if __name__ == "__main__":
    sys.exit(main())
