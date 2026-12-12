#!/usr/bin/env python3
"""
Detect production functions drifting from main.

For seven months nothing deployed the edge functions, so every deploy was
someone running the CLI by hand — and a hand deploy ships whatever branch is
checked out. On 2026-08-26 production ran matcher code that was on no shipped
branch for several hours, twice, and nothing anywhere reported it.

Two checks:

  behind  main has commits touching supabase/functions/** or config.toml that
          no successful Deploy Functions run has shipped. A deploy was missed.

  ahead   a deployed function's code differs from main. Something deployed
          outside CI — a hand deploy, from an unknown source.

"Ahead" compares the code itself, not timestamps. It used to compare the last
update time against the last CI deploy, which raised a standing alarm for a
hand deploy of identical code (summary-scan, Oct 2026) that could never clear
without another deploy.

Needs the supabase CLI, SUPABASE_ACCESS_TOKEN, PROJECT_REF, and gh authenticated.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

WATCHED = ("supabase/functions/", "supabase/config.toml")


def sh(*args: str) -> str:
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout.strip()


def differing_files(ref: str, slug: str, repo_root: Path) -> list[str]:
    """Download one deployed function and list files whose content differs from the repo."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "supabase").mkdir()
        (Path(tmp) / "supabase" / "config.toml").write_text('project_id = "drift-check"\n')
        subprocess.run(
            ["supabase", "functions", "download", slug, "--project-ref", ref, "--use-api"],
            cwd=tmp, capture_output=True, text=True, check=True,
        )
        base = Path(tmp) / "supabase" / "functions"
        out = []
        for f in sorted(p for p in base.rglob("*") if p.is_file()):
            rel = f.relative_to(base)
            mine = repo_root / "supabase" / "functions" / rel
            # Line endings are not a code difference.
            if not mine.is_file() or f.read_bytes().replace(b"\r\n", b"\n") != mine.read_bytes().replace(b"\r\n", b"\n"):
                out.append(str(rel))
        return out


def main() -> int:
    ref = os.environ["PROJECT_REF"]
    repo = os.environ.get("GITHUB_REPOSITORY", "jamesringldr/vanyshr-mono")

    main_sha = sh("git", "rev-parse", "origin/main")

    runs = json.loads(
        sh("gh", "api", f"repos/{repo}/actions/workflows/deploy-functions.yml/runs"
                        "?status=success&branch=main&per_page=1")
    )["workflow_runs"]
    if not runs:
        print("::error::No successful Deploy Functions run has ever completed.")
        return 1

    last = runs[0]
    deployed_sha = last["head_sha"]

    print(f"main            {main_sha[:7]}")
    print(f"last deployed   {deployed_sha[:7]}  (run {last['id']}, {last['updated_at']})")

    problems = []

    # --- behind: undeployed function changes sitting on main ----------------
    if deployed_sha != main_sha:
        changed = sh("git", "diff", "--name-only", deployed_sha, main_sha).splitlines()
        relevant = [f for f in changed if f.startswith(WATCHED)]
        if relevant:
            problems.append(
                "PRODUCTION IS BEHIND MAIN — these are committed but never deployed:\n"
                + "\n".join(f"    {f}" for f in relevant[:20])
            )
        else:
            print("  (main has moved, but not in a way that affects functions)")

    # --- ahead: deployed code that is not what main has --------------------
    deployed = {f["slug"] for f in json.loads(sh("supabase", "functions", "list", "--project-ref", ref, "-o", "json"))}
    local = {
        d for d in os.listdir("supabase/functions")
        if os.path.isdir(f"supabase/functions/{d}") and not d.startswith("_")
    }
    repo_root = Path.cwd()
    rogue = []
    for slug in sorted(deployed & local):  # others are from vanyshr-admin or hand-deployed; not ours to police
        rogue += [f"    {slug}: {rel}" for rel in differing_files(ref, slug, repo_root)]
    if rogue:
        problems.append(
            "DEPLOYED CODE DIFFERS FROM MAIN — a hand deploy from an unknown source:\n"
            + "\n".join(rogue)
        )

    if problems:
        print()
        for p in problems:
            print(f"  {p}")
        print("\n  Fix by merging to main (CI deploys) or re-running Deploy Functions.")
        return 1

    print(f"\n✓ no drift — all {len(deployed & local)} deployed functions match main")
    return 0


if __name__ == "__main__":
    sys.exit(main())
