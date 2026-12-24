#!/usr/bin/env python3
"""Release CLI for publishing generated Kaspi Tech Studio HTML to an orphan git branch.

Builds (optionally), tests (optionally), validates, stages static HTML with
Cloudflare Pages metadata (`_headers`, `robots.txt`), creates a single-commit
orphan snapshot on the target branch without touching the active branch or
working tree, and force-pushes it to the configured remote.

Uses only the Python standard library.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import gzip
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

EXPECTED_CATEGORY_SLUGS: tuple[str, ...] = (
    "monitors",
    "cpus",
    "gpus",
    "motherboards",
    "ram",
    "ssds",
    "hdds",
    "psu",
    "coolers",
    "cases",
    "mice",
    "keyboards",
    "headphones",
    "controllers",
    "smartphones",
    "tablets",
    "meat_grinders",
)

REQUIRED_EXTRA_FILES: tuple[str, ...] = (
    "index.html",
    "global_monitors.html",
)

TEMP_FILE_PREFIXES: tuple[str, ...] = ("_probe_", "_shot_")
DEFAULT_MAX_FILE_BYTES = 24 * 1024 * 1024
DEFAULT_BRANCH = "deploy"
DEFAULT_REMOTE = "origin"
DEFAULT_STUDIO_DIR = "studio"
DEFAULT_URL = "https://bench.showalove.ru"

HEADERS_CONTENT = (
    "/*\n"
    "  X-Content-Type-Options: nosniff\n"
    "  Referrer-Policy: strict-origin-when-cross-origin\n"
    "\n"
    "/*.html\n"
    "  Cache-Control: public, max-age=300, must-revalidate\n"
)

ROBOTS_CONTENT = "User-agent: *\nAllow: /\n"


def _required_html_names() -> tuple[str, ...]:
    return REQUIRED_EXTRA_FILES + tuple(f"{slug}.html" for slug in EXPECTED_CATEGORY_SLUGS)


def _is_publishable_html(path: Path) -> bool:
    return path.is_file() and not path.name.startswith(".") and path.name.endswith(".html")


def validate_studio_dir(
    studio_dir: Path | str,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
) -> list[Path]:
    """Validate studio output before staging and return top-level HTML files."""
    studio_path = Path(studio_dir)
    if not studio_path.is_dir():
        raise ValueError(f"Studio directory does not exist or is not a directory: {studio_path}")

    missing = [name for name in _required_html_names() if not (studio_path / name).is_file()]
    if missing:
        raise ValueError(
            f"Missing required HTML file(s) in {studio_path}: {', '.join(missing)}"
        )

    temp_artifacts: list[str] = []
    oversized: list[str] = []
    for entry in sorted(studio_path.rglob("*")):
        rel = entry.relative_to(studio_path).as_posix()
        if entry.name.startswith(TEMP_FILE_PREFIXES):
            temp_artifacts.append(rel)
        if entry.is_file():
            size = entry.stat().st_size
            if size > max_file_bytes:
                size_mib = size / (1024 * 1024)
                limit_mib = max_file_bytes / (1024 * 1024)
                oversized.append(f"{rel} ({size_mib:.2f} MiB > {limit_mib:.2f} MiB)")

    if temp_artifacts:
        raise ValueError(
            f"Temporary artifact(s) found in {studio_path}: {', '.join(temp_artifacts)}"
        )
    if oversized:
        raise ValueError(
            f"File(s) exceed Cloudflare Pages safety limit in {studio_path}: {', '.join(oversized)}"
        )

    return sorted(
        (p for p in studio_path.iterdir() if _is_publishable_html(p)),
        key=lambda p: p.name,
    )


def stage_publish_dir(studio_dir: Path | str, staging_dir: Path | str) -> list[Path]:
    """Copy only top-level non-hidden `*.html` files and write `_headers` & `robots.txt`."""
    studio_path = Path(studio_dir)
    staging_path = Path(staging_dir)
    staging_path.mkdir(parents=True, exist_ok=True)

    staged: list[Path] = []
    for src in sorted(studio_path.iterdir(), key=lambda p: p.name):
        if _is_publishable_html(src):
            dst = staging_path / src.name
            shutil.copy2(src, dst)
            staged.append(dst)

    headers_path = staging_path / "_headers"
    headers_path.write_text(HEADERS_CONTENT, encoding="utf-8", newline="\n")
    staged.append(headers_path)

    robots_path = staging_path / "robots.txt"
    robots_path.write_text(ROBOTS_CONTENT, encoding="utf-8", newline="\n")
    staged.append(robots_path)

    return sorted(staged, key=lambda p: p.name)


def compute_bundle_stats(directory: Path | str) -> dict[str, object]:
    """Compute file count, raw byte/MiB totals, gzip byte/MiB totals, and largest file stats."""
    root = Path(directory)
    files = sorted((p for p in root.rglob("*") if p.is_file()), key=lambda p: p.relative_to(root).as_posix())

    per_file: list[dict[str, object]] = []
    total_raw = 0
    total_gzip = 0
    largest_name = ""
    largest_raw = 0
    largest_gzip = 0

    for path in files:
        data = path.read_bytes()
        raw_bytes = len(data)
        gzip_bytes = len(gzip.compress(data, compresslevel=6, mtime=0))
        rel_name = path.relative_to(root).as_posix()
        per_file.append(
            {
                "name": rel_name,
                "raw_bytes": raw_bytes,
                "gzip_bytes": gzip_bytes,
            }
        )
        total_raw += raw_bytes
        total_gzip += gzip_bytes
        if raw_bytes > largest_raw or (raw_bytes == largest_raw and not largest_name):
            largest_name = rel_name
            largest_raw = raw_bytes
            largest_gzip = gzip_bytes

    return {
        "file_count": len(files),
        "total_raw_bytes": total_raw,
        "total_gzip_bytes": total_gzip,
        "total_raw_mb": total_raw / (1024 * 1024),
        "total_gzip_mb": total_gzip / (1024 * 1024),
        "largest_file": largest_name,
        "largest_raw_bytes": largest_raw,
        "largest_gzip_bytes": largest_gzip,
        "largest_raw_mb": largest_raw / (1024 * 1024),
        "largest_gzip_kb": largest_gzip / 1024,
        "files": per_file,
    }


def _run_git(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
    capture_output: bool = True,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        check=True,
        text=True,
        capture_output=capture_output,
    )


def create_orphan_commit(
    repo_root: Path | str,
    staging_dir: Path | str,
    branch: str,
    message: str,
) -> str:
    """Create a single-commit orphan snapshot on `refs/heads/<branch>` without touching HEAD or index."""
    repo_path = Path(repo_root).resolve()
    staging_path = Path(staging_dir).resolve()

    if not branch:
        raise ValueError("Target branch name must not be empty.")
    try:
        _run_git(["check-ref-format", "--branch", branch], cwd=repo_path)
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"Invalid target branch name: {branch!r}") from exc

    git_dir_out = _run_git(["rev-parse", "--absolute-git-dir"], cwd=repo_path).stdout.strip()
    git_dir = Path(git_dir_out)

    # Guard against overwriting the user's currently checked-out branch ref.
    head_check = subprocess.run(
        ["git", f"--git-dir={git_dir}", "symbolic-ref", "--quiet", "--short", "HEAD"],
        cwd=repo_path,
        check=False,
        text=True,
        capture_output=True,
    )
    current_branch = head_check.stdout.strip() if head_check.returncode == 0 else ""
    if current_branch == branch:
        raise ValueError(
            f"Refusing to overwrite currently checked-out branch {branch!r}. "
            "Switch to main (or another branch) before publishing."
        )

    base_env = {
        k: v for k, v in os.environ.items() if k not in {"GIT_DIR", "GIT_WORK_TREE"}
    }

    with tempfile.TemporaryDirectory(prefix="kaspi_git_index_") as tmp_dir:
        tmp_index = Path(tmp_dir) / "index"
        env = {**base_env, "GIT_INDEX_FILE": str(tmp_index)}

        _run_git(
            [f"--git-dir={git_dir}", f"--work-tree={staging_path}", "add", "-f", "-A"],
            cwd=repo_path,
            env=env,
        )
        tree_sha = _run_git(
            [f"--git-dir={git_dir}", f"--work-tree={staging_path}", "write-tree"],
            cwd=repo_path,
            env=env,
        ).stdout.strip()
        commit_sha = _run_git(
            [f"--git-dir={git_dir}", "commit-tree", tree_sha, "-m", message],
            cwd=repo_path,
            env=env,
        ).stdout.strip()
        _run_git(
            [f"--git-dir={git_dir}", "update-ref", f"refs/heads/{branch}", commit_sha],
            cwd=repo_path,
            env=env,
        )

    return commit_sha


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build, verify, and publish studio/ HTML to an orphan deploy branch."
    )
    parser.add_argument(
        "--with-global",
        action="store_true",
        help="Also rebuild global_monitors.html using global_monitors.py --offline.",
    )
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="Skip running build_studio.py (and global_monitors.py).",
    )
    parser.add_argument(
        "--skip-tests",
        action="store_true",
        help="Skip running unittest discovery on tests/.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Create the local orphan commit and print summary without pushing.",
    )
    parser.add_argument(
        "--branch",
        default=DEFAULT_BRANCH,
        help=f"Target orphan git branch (default: {DEFAULT_BRANCH}).",
    )
    parser.add_argument(
        "--remote",
        default=DEFAULT_REMOTE,
        help=f"Git remote to force-push to (default: {DEFAULT_REMOTE}).",
    )
    parser.add_argument(
        "--message",
        default=None,
        help="Custom commit message for the orphan deploy snapshot.",
    )
    parser.add_argument(
        "--studio-dir",
        default=DEFAULT_STUDIO_DIR,
        help=f"Path to generated studio HTML directory (default: {DEFAULT_STUDIO_DIR}).",
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_URL,
        help=f"Live deployment URL printed in summary (default: {DEFAULT_URL}).",
    )
    return parser.parse_args(argv)


def _format_summary(
    stats: dict[str, object],
    *,
    branch: str,
    remote: str,
    commit_sha: str,
    url: str,
    dry_run: bool,
) -> str:
    short_sha = commit_sha[:7]
    push_line = (
        f"Push: skipped (--dry-run); local refs/heads/{branch} updated"
        if dry_run
        else f"Push: force-pushed {branch}:{branch} to {remote}"
    )
    largest_file = stats["largest_file"]
    largest_raw_mb = stats["largest_raw_mb"]
    largest_gzip_kb = stats["largest_gzip_kb"]
    return "\n".join(
        [
            "=== Publish Summary ===",
            f"Files: {stats['file_count']}",
            f"Total raw size: {stats['total_raw_mb']:.2f} MiB",
            f"Total gzip size: {stats['total_gzip_mb']:.2f} MiB",
            f"Largest file: {largest_file} ({largest_raw_mb:.2f} MiB raw, {largest_gzip_kb:.1f} KiB gzip)",
            f"Branch/commit: {branch} @ {short_sha}",
            push_line,
            f"Live URL: {url}",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    repo_root = Path(__file__).resolve().parent
    raw_studio = Path(args.studio_dir)
    studio_dir = raw_studio if raw_studio.is_absolute() else repo_root / raw_studio

    try:
        if not args.skip_build:
            print(f"[1/5] Building studio via {sys.executable} build_studio.py ...")
            subprocess.run([sys.executable, "build_studio.py"], cwd=repo_root, check=True)
            if args.with_global:
                print(
                    f"[1/5] Rebuilding global monitors via {sys.executable} global_monitors.py --offline ..."
                )
                subprocess.run(
                    [sys.executable, "global_monitors.py", "--offline"],
                    cwd=repo_root,
                    check=True,
                )

        if not args.skip_tests:
            print(f"[2/5] Running tests via {sys.executable} -m unittest discover -s tests ...")
            subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                cwd=repo_root,
                check=True,
            )

        print(f"[3/5] Validating {studio_dir} ...")
        validate_studio_dir(studio_dir)

        with tempfile.TemporaryDirectory(prefix="kaspi_publish_") as tmp_dir:
            staging_dir = Path(tmp_dir) / "site"
            print(f"[4/5] Staging HTML, _headers, and robots.txt into {staging_dir} ...")
            stage_publish_dir(studio_dir, staging_dir)
            stats = compute_bundle_stats(staging_dir)

            message = args.message
            if not message:
                stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                message = (
                    f"Deploy studio snapshot ({stamp}) — "
                    f"{stats['file_count']} files, {stats['total_raw_mb']:.2f} MiB"
                )

            commit_sha = create_orphan_commit(repo_root, staging_dir, args.branch, message)

        if not args.dry_run:
            print(f"[5/5] Force-pushing {args.branch} to {args.remote} ...")
            subprocess.run(
                [
                    "git",
                    "-c", "http.postBuffer=52428800",
                    "-c", "http.version=HTTP/1.1",
                    "push", "--force", args.remote, f"{args.branch}:{args.branch}",
                ],
                cwd=repo_root,
                check=True,
            )
        else:
            print("[5/5] Dry run enabled; skipping git push.")

        print(
            _format_summary(
                stats,
                branch=args.branch,
                remote=args.remote,
                commit_sha=commit_sha,
                url=args.url,
                dry_run=args.dry_run,
            )
        )
        return 0
    except (ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
