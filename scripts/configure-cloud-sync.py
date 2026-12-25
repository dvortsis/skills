"""Inspect or change the GitHub Actions settings that distribute skills to projects.

Requires an authenticated GitHub CLI (`gh`). Secret values are never read or
printed; only secret names are checked.
"""
import argparse
import json
import re
import subprocess

DEFAULT_REPO = "dvortsis/skills"
WORKFLOW = "sync-skills.yml"
WORKFLOW_NAME = "Validate and distribute skills"
TOKEN = "SKILL_SYNC_TOKEN"
REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+")


def validate_targets(targets: list[str], source_repo: str) -> list[str]:
    """Return the targets in order, or raise ValueError for an unusable list."""
    if not targets:
        raise ValueError("Provide at least one target repository.")
    seen = set()
    for target in targets:
        if not isinstance(target, str) or not REPO_RE.fullmatch(target):
            raise ValueError(f"Invalid target repository (expected OWNER/REPO): {target!r}")
        key = target.casefold()
        if key == source_repo.casefold():
            raise ValueError(f"The source repository cannot be a target: {target}")
        if key in seen:
            raise ValueError(f"Duplicate target repository: {target}")
        seen.add(key)
    return list(targets)


def gh(*args: str) -> str:
    try:
        result = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8",
                                errors="replace", stdin=subprocess.DEVNULL, timeout=60)
    except FileNotFoundError as exc:
        raise RuntimeError("GitHub CLI (gh) was not found. Install it and run `gh auth login`.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"gh {args[0]} {args[1]} timed out.") from exc
    if result.returncode:
        detail = result.stderr.strip() or f"exit code {result.returncode}"
        raise RuntimeError(f"gh {args[0]} {args[1]} failed: {detail}")
    return result.stdout


def has_token(repo: str) -> bool:
    secrets = json.loads(gh("secret", "list", "--repo", repo, "--json", "name"))
    return any(secret["name"] == TOKEN for secret in secrets)


def print_token_help(repo: str) -> None:
    print(f"""
{TOKEN} is missing from {repo}, so distribution cannot reach the target repositories.
  1. Create a fine-grained GitHub personal access token scoped to the target repositories with:
       Contents: Read and write
       Pull requests: Read and write
  2. Store it (gh prompts for the value):
       gh secret set {TOKEN} --repo {repo}
""")


def list_settings(repo: str) -> bool:
    """Print the current settings. Return False when any of them could not be read."""
    complete = True
    try:
        variables = {item["name"]: item["value"]
                     for item in json.loads(gh("variable", "list", "--repo", repo, "--json", "name,value"))}
        print(f"SKILL_TARGETS: {variables.get('SKILL_TARGETS') or 'not set (distribution disabled)'}")
        print(f"SKILL_AUTO_MERGE: {variables.get('SKILL_AUTO_MERGE') or 'not set (defaults to true)'}")
    except RuntimeError as exc:
        complete = False
        print(f"Variables: could not be read ({exc})")
    try:
        runs = json.loads(gh("run", "list", "--repo", repo, "--workflow", WORKFLOW, "--limit", "5",
                             "--json", "status,conclusion,event,headBranch,createdAt,url"))
        print(f"Latest '{WORKFLOW_NAME}' runs:")
        for run in runs:
            print(f"  {run['createdAt']}  {run['conclusion'] or run['status']}  "
                  f"{run['event']} on {run['headBranch']}  {run['url']}")
        if not runs:
            print("  none")
    except RuntimeError as exc:
        complete = False
        print(f"Workflow runs: could not be read ({exc})")
    return complete


def set_targets(repo: str, targets: list[str]) -> None:
    targets = validate_targets(targets, repo)
    # Canonical names expose renamed repositories that point to the source or to each other.
    canonical = [json.loads(gh("repo", "view", target, "--json", "nameWithOwner"))["nameWithOwner"]
                 for target in targets]
    body = json.dumps(validate_targets(canonical, repo))
    gh("variable", "set", "SKILL_TARGETS", "--repo", repo, "--body", body)
    print(f"Set SKILL_TARGETS to {body}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=DEFAULT_REPO, metavar="OWNER/REPO",
                        help="Skills source repository (default: %(default)s).")
    parser.add_argument("--list", action="store_true", help="Show settings and recent workflow runs.")
    parser.add_argument("--set-targets", nargs="+", metavar="REPO",
                        help="Replace SKILL_TARGETS with these OWNER/REPO names.")
    parser.add_argument("--auto-merge", choices=("true", "false"), help="Set SKILL_AUTO_MERGE.")
    parser.add_argument("--trigger", action="store_true", help=f"Run the '{WORKFLOW_NAME}' workflow.")
    args = parser.parse_args(argv)
    if not REPO_RE.fullmatch(args.repo):
        parser.error(f"--repo must be OWNER/REPO: {args.repo!r}")
    if not (args.list or args.set_targets or args.auto_merge or args.trigger):
        parser.error("choose at least one of --list, --set-targets, --auto-merge or --trigger")

    if args.set_targets:
        set_targets(args.repo, args.set_targets)
    if args.auto_merge:
        gh("variable", "set", "SKILL_AUTO_MERGE", "--repo", args.repo, "--body", args.auto_merge)
        print(f"Set SKILL_AUTO_MERGE to {args.auto_merge}")
    complete = list_settings(args.repo) if args.list else True

    # A failed lookup is not evidence that the secret is missing.
    try:
        token_present = has_token(args.repo)
        print(f"{TOKEN}: {'present' if token_present else 'missing'}")
        if not token_present:
            print_token_help(args.repo)
            if args.trigger:
                print(f"WARNING: triggering without {TOKEN}; distribution jobs will fail.", flush=True)
    except RuntimeError as exc:
        complete = False
        print(f"{TOKEN}: could not be checked ({exc})")

    if args.trigger:
        gh("workflow", "run", WORKFLOW, "--repo", args.repo)
        print(f"Triggered '{WORKFLOW_NAME}' in {args.repo}.")
    return 0 if complete else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from error
