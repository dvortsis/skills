#!/usr/bin/env python3
"""Resolve a model family name (opus, sonnet, astra, neon, ...) to the newest model each CLI offers.

A full, versioned model ID is never changed. A bare family name resolves to the newest model the CLI lists
in that family, so a new release is used as soon as the CLI's own model list has it. Unknown names, and any
failure to read a model list, pass through unchanged.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

EFFORT_TIERS = ("low", "medium", "high", "xhigh", "max")
VENDOR_PREFIXES = ("claude", "gpt", "gemini")
CONTEXT_SUFFIX = re.compile(r"(\[[^\]]+\])$")  # e.g. opus[1m]


def _run(argv: list[str], timeout: int = 30) -> str:
    exe = shutil.which(argv[0])
    if not exe:
        return ""
    proc = subprocess.run(
        [exe, *argv[1:]], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout
    )
    return (proc.stdout or "") if proc.returncode == 0 else ""


def parse_model_id(model_id: str) -> tuple[str, tuple[int, ...], str]:
    """Split an ID into (family, version, effort tier).

    claude-opus-5-6 -> ("opus", (5, 6), ""); gpt-6.3-astra -> ("astra", (6, 3), "");
    gemini-4-neon-high -> ("neon", (4,), "high"); claude-haiku-4-5-20251001 -> ("haiku", (4, 5), "").
    """
    tokens = [t for t in re.split(r"[-.]", model_id.strip().lower()) if t]
    if tokens and tokens[0] in VENDOR_PREFIXES:
        tokens = tokens[1:]
    tier = tokens.pop() if len(tokens) > 1 and tokens[-1] in EFFORT_TIERS else ""
    version = tuple(int(t) for t in tokens if t.isdigit() and len(t) < 8)  # 8 digits is a date stamp
    family = "-".join(t for t in tokens if not t.isdigit())
    return family, version, tier


def _is_family_name(requested: str) -> bool:
    """True for a bare family such as 'opus', 'Opus' or 'neon-high'; false for anything with a version."""
    return bool(requested) and not any(ch.isdigit() for ch in requested)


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
    for m in config.get("models", []):
        if not isinstance(m, dict) or m.get("disabled") or m.get("section") == "deprecated":
            continue
        family = (m.get("runtime") or {}).get("family") or parse_model_id(m.get("id", ""))[0]
        models.append({"id": m.get("id", ""), "label": m.get("name", ""), "family": family})
    return models


def codex_models() -> list[dict[str, Any]]:
    try:
        data = json.loads(_run(["codex", "debug", "models"]) or "{}")
    except ValueError:
        return []
    return [
        {"id": m["slug"], "label": m.get("display_name", m["slug"]), "family": parse_model_id(m["slug"])[0]}
        for m in data.get("models", [])
        if isinstance(m, dict) and m.get("slug") and m.get("visibility") == "list"
    ]


def agy_models(text: str | None = None) -> list[dict[str, Any]]:
    if text is None:
        text = _run(["agy", "models"], timeout=30)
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


def newest_in_family(
    models: list[dict[str, Any]], family: str, tier: str = "", prefer_tier: str = ""
) -> str:
    """Highest-version model in the family. With effort tiers in the IDs, keep the requested tier."""
    family = family.lower()
    candidates = []
    for order, m in enumerate(models):
        fam, version, id_tier = parse_model_id(m["id"])
        if (m.get("family") or fam).lower() == family:
            candidates.append((version, id_tier, order, m["id"]))
    if not candidates:
        return ""
    newest = max(c[0] for c in candidates)
    top = [c for c in candidates if c[0] == newest]
    if all(not c[1] for c in top):
        return min(top, key=lambda c: c[2])[3]
    for wanted in (tier,) if tier else (prefer_tier, "high"):
        match = [c for c in top if wanted and c[1] == wanted]
        if match:
            return match[0][3]
    return "" if tier else min(top, key=lambda c: c[2])[3]


def resolve_model(
    agent: str,
    requested: str,
    *,
    effort: str = "",
    lister: Callable[[str], list[dict[str, Any]]] | None = None,
    catalog_dir: Path | None = None,
) -> tuple[str, str]:
    """Return (model to pass, note). A full ID, or a name no list knows, comes back unchanged."""
    requested = (requested or "").strip()
    suffix_match = CONTEXT_SUFFIX.search(requested)
    suffix = suffix_match.group(1) if suffix_match else ""
    base = requested[: len(requested) - len(suffix)] if suffix else requested
    if not _is_family_name(base):
        return requested, ""
    family, _, tier = parse_model_id(base)

    try:
        if agent == "claude" and lister is None:
            alias = claude_catalog(catalog_dir).get("provider_alias_targets", {}).get(family.lower(), {})
            target = alias.get("default") if isinstance(alias, dict) else ""
            if target:
                return target + suffix, f"'{requested}' resolved to the newest {family} model, {target}{suffix}."
        if lister:
            models = lister(agent)
        elif agent == "claude":
            models = claude_models(catalog_dir)
        else:
            models = list_for_agent(agent)
        resolved = newest_in_family(models, family, tier=tier, prefer_tier=effort)
    except Exception as exc:  # noqa: BLE001 - a lookup failure must never block the turn
        return requested, f"Could not read the {agent} model list ({exc}); passed '{requested}' through."
    if not resolved:
        return requested, f"No {agent} model family '{family}' found; passed '{requested}' through."
    return resolved + suffix, f"'{requested}' resolved to the newest {family} model, {resolved}{suffix}."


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


def list_for_agent(agent: str) -> list[dict[str, Any]]:
    if agent == "claude":
        return claude_models()
    if agent == "codex":
        return codex_models()
    return agy_models()


def newest_by_family(models: list[dict[str, Any]]) -> dict[str, str]:
    families = sorted({m["family"] for m in models if m.get("family")})
    return {f: newest_in_family(models, f) for f in families}
