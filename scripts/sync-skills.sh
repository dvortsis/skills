#!/usr/bin/env bash
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
project="${1:?Pass the path of a project checkout}"
if [[ "${2:-}" != --offline ]]; then
  [[ "$(git -C "$repo" branch --show-current)" == main && -z "$(git -C "$repo" status --porcelain)" ]] || {
    echo 'Expected a clean main checkout of the Skills repository.' >&2
    exit 1
  }
  git -C "$repo" fetch origin main
  git -C "$repo" merge-base --is-ancestor HEAD FETCH_HEAD
  git -C "$repo" merge --ff-only FETCH_HEAD
fi
python3 "$repo/scripts/verify-skills.py" --project "$project"
