#!/usr/bin/env python3
"""Resolve a model family name (opus, sonnet, astra, neon, ...) to the newest model each CLI offers.

A full, versioned model ID is never changed. A bare family name resolves to the newest model the CLI lists
in that family, so a new release is used as soon as the CLI's own model list has it. Unconstrained aliases pass through with a warning if discovery fails.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from functools import lru_cache

from pathlib import Path
from typing import Any

import bounded_io

EFFORT_TIERS = ("low", "medium", "high", "xhigh", "max")
VENDOR_PREFIXES = ("claude", "gpt", "gemini")


@dataclass(frozen=True)
class Model:
    vendor: str
    family: str
    version: tuple[int, ...]
    date: int
    tier: str
    suffix: str
    concrete: bool


@lru_cache(maxsize=2048)
def parse(value: str) -> Model:
    base = value.strip().lower()
    suffix = "[1m]" if base.endswith("[1m]") else ""
    base = base.removesuffix(suffix).strip()
    if "[" in base or "]" in base:
        raise ValueError("Invalid or repeated context suffix.")
    parts = [p for p in re.split(r"[-.]", base) if p]
    vendor = parts.pop(0) if parts and parts[0] in VENDOR_PREFIXES else ""
    tier = parts.pop() if len(parts) > 1 and parts[-1] in EFFORT_TIERS else ""
    version = tuple(int(t) for t in parts if t.isdecimal() and len(t) < 8)
    date = next((int(t) for t in parts if t.isdecimal() and len(t) == 8), 0)
    family = "-".join(t for t in parts if not t.isdecimal())
    return Model(vendor, family, version, date, tier, suffix, any(c.isdigit() for c in base))


def parse_model_id(model_id):
    parsed = parse(model_id)
    return parsed.family, parsed.version, parsed.tier


@dataclass(frozen=True)
class Resolution:
    model: str
    note: str = ""

    @property
    def state(self):
        if not self.model:
            return "provider_default"
        return "resolved" if parse(self.model).concrete else "unresolved_alias"

    def __iter__(self):
        return iter((self.model, self.note))

    def __getitem__(self, index):
        return (self.model, self.note)[index]


def _run(argv, timeout=30, *, executable="", env=None, cwd=None):
    exe = executable or shutil.which(argv[0])
    if not exe:
        return ""
    result = bounded_io.run([exe, *argv[1:]], timeout=timeout, env=env, cwd=cwd)
    if result.error_kind == "termination_unconfirmed":
        raise bounded_io.TerminationUnconfirmed
    return result.stdout if result.returncode == 0 and not result.error_kind else ""


def eligible(m):
    return (isinstance(m, dict) and not m.get("disabled") and not m.get("deprecated")
            and m.get("section") != "deprecated" and m.get("visibility", "list") == "list")


def claude_catalog(catalog_dir: Path | None = None) -> dict[str, Any]:
    """The newest Claude Code model catalog cache (the CLI refreshes it from the server)."""
    catalog_dir = catalog_dir or Path.home() / ".claude" / "cache" / "model-catalog"
    best: dict[str, Any] = {}
    for path in sorted(catalog_dir.glob("*-cc.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("fetchedAt", 0) >= best.get("fetchedAt", -1):
            best = data
    return best.get("catalog", {}).get("config", {}) if best else {}


def claude_models(catalog_dir: Path | None = None) -> list[dict[str, Any]]:
    config = claude_catalog(catalog_dir)
    models = []
    rows = config.get("models", [])
    known = {m["id"] for m in rows if isinstance(m, dict) and isinstance(m.get("id"), str)}
    excluded = {m["id"] for m in rows if isinstance(m, dict) and m.get("id") and not eligible(m)}
    for m in rows:
        if not eligible(m) or not m.get("id") or m["id"] in excluded:
            continue
        family = (m.get("runtime") or {}).get("family") or parse(m["id"]).family
        models.append({"id": m["id"], "label": m.get("name", ""), "family": family})
    # Some caches advertise a new concrete target before the model row appears.
    # Put it through the same list and ranking path, never resurrect excluded rows.
    for family, alias in (config.get("provider_alias_targets") or {}).items():
        target = alias.get("default") if eligible(alias) else None
        if not isinstance(target, str) or target in known:
            continue
        spec = parse(target)
        if spec.concrete and spec.family == family.lower() and target.removesuffix("[1m]") not in excluded:
            models.append({"id": target, "label": target, "family": family})
    return models


def codex_models(**context) -> list[dict[str, Any]]:
    try:
        data = json.loads(_run(["codex", "debug", "models"], **context) or "{}")
    except ValueError:
        return []
    return [
        {"id": m["slug"], "label": m.get("display_name", m["slug"]), "family": parse_model_id(m["slug"])[0]}
        for m in data.get("models", [])
        if eligible(m) and m.get("slug") and m.get("visibility") == "list"
    ]


def agy_models(text: str | None = None, **context) -> list[dict[str, Any]]:
    if text is None:
        text = _run(["agy", "models"], **context)
    models = []
    for line in text.splitlines():
        trimmed = line.strip()
        if not trimmed or trimmed.lower().startswith("fetching "):
            continue
        parts = trimmed.split("\t", 1)
        model_id = parts[0].strip()
        label = parts[1].strip() if len(parts) > 1 else model_id
        models.append({"id": model_id, "label": label, "family": parse_model_id(model_id)[0]})
    return models


def newest_in_family(models, family, tier="", prefer_tier="", vendor=""):
    candidates = []
    for m in models:
        if not eligible(m) or not m.get("id"):
            continue
        parsed = parse(m["id"])
        if (m.get("family") or parsed.family).lower() != family.lower():
            continue
        if (vendor and parsed.vendor != vendor) or (tier and parsed.tier != tier):
            continue
        rank = (parsed.version, parsed.date, bool(prefer_tier and parsed.tier == prefer_tier),
                parsed.tier == "high", m["id"])
        candidates.append(rank)
    return max(candidates)[-1] if candidates else ""


def validate_request(requested, effort):
    spec = parse(requested)
    if spec.tier and effort and effort != spec.tier:
        raise ValueError("Model tier conflicts with --effort.")
    return spec


def resolve_model(agent, requested, *, effort="", lister=None, catalog_dir=None,
                  executable="", env=None, cwd=None, timeout=30) -> Resolution:
    requested = (requested or "").strip()
    spec = validate_request(requested, effort)
    if not requested or spec.concrete:
        return Resolution(requested)
    try:
        if lister:
            rows = lister(agent)
        elif agent == "claude":
            rows = claude_models(catalog_dir)
        else:
            rows = list_for_agent(agent, executable=executable, env=env, cwd=cwd, timeout=timeout)
        resolved = newest_in_family(rows, spec.family, spec.tier, effort, spec.vendor)
    except bounded_io.TerminationUnconfirmed:
        raise
    except Exception:
        resolved = ""
    if not resolved:
        if spec.tier:
            raise ValueError("Cannot confirm a model matching the requested tier.")
        return Resolution(requested, f"No confirmed {agent} model match. Passing alias through, continuity unverified.")
    if spec.suffix and not parse(resolved).suffix:
        resolved += spec.suffix
    return Resolution(resolved, f"Resolved {requested} to {resolved}.")


def claude_default_model(cwd: str = "", home: Path | None = None, env: dict[str, str] | None = None) -> str:
    """The model a Claude Code turn in `cwd` uses when no --model is given, per env and settings files."""
    env = os.environ if env is None else env
    if env.get("ANTHROPIC_MODEL", "").strip():
        return env["ANTHROPIC_MODEL"].strip()
    project = Path(cwd or os.getcwd()) / ".claude"
    home = home or Path.home()
    for path in (project / "settings.local.json", project / "settings.json", home / ".claude" / "settings.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        value = data.get("model") if isinstance(data, dict) else None
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def list_for_agent(agent: str, **context) -> list[dict[str, Any]]:
    if agent == "claude":
        return claude_models()
    if agent == "codex":
        return codex_models(**context)
    return agy_models(**context)


def newest_by_family(models: list[dict[str, Any]]) -> dict[str, str]:
    families = sorted({m.get("family") or parse(m["id"]).family for m in models if eligible(m) and m.get("id")})
    return {f: newest_in_family(models, f) for f in families}
