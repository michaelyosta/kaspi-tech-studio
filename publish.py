#!/usr/bin/env python3
"""Release CLI for publishing generated Kaspi Tech Studio SPA to an orphan git branch.

Builds (optionally), tests (optionally), validates, stages the SPA shell,
assets, lazy JSON datasets, and Cloudflare Pages metadata (`_redirects`,
`_headers`, `robots.txt`), creates a single-commit orphan snapshot on the target
branch without touching the active branch or working tree, and force-pushes it
to the configured remote.

Uses only the Python standard library.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import gzip
import json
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

EXPECTED_ASSET_FILES: tuple[str, ...] = (
    "theme.css",
    "app.css",
    "icons.js",
    "utils.js",
    "app.js",
    "hub.js",
    "category.js",
    "monitors-db.js",
)

REQUIRED_ROOT_FILES: tuple[str, ...] = (
    "index.html",
    "_redirects",
    "_headers",
    "robots.txt",
)

REQUIRED_DATA_FILES: tuple[str, ...] = (
    "manifest.json",
    "methodology.json",
    "global_monitors.json",
)

STAGE_SUBDIRS: tuple[str, ...] = ("assets", "data")
TEMP_FILE_PREFIXES: tuple[str, ...] = ("_probe_", "_shot_")
DEFAULT_MAX_FILE_BYTES = 24 * 1024 * 1024
MAX_GLOBAL_MONITORS_JSON_BYTES = 3_500_000
DEFAULT_BRANCH = "deploy"
DEFAULT_REMOTE = "origin"
DEFAULT_STUDIO_DIR = "studio"
DEFAULT_URL = "https://bench.showalove.ru"


def _required_rel_paths() -> tuple[str, ...]:
    paths: list[str] = list(REQUIRED_ROOT_FILES)
    paths.extend(f"assets/{name}" for name in EXPECTED_ASSET_FILES)
    paths.extend(f"data/{name}" for name in REQUIRED_DATA_FILES)
    paths.extend(f"data/categories/{slug}.json" for slug in EXPECTED_CATEGORY_SLUGS)
    return tuple(paths)


def _is_skipped_entry(rel_parts: tuple[str, ...]) -> bool:
    return any(
        part.startswith(".") or part == "__pycache__" or part.startswith(TEMP_FILE_PREFIXES)
        for part in rel_parts
    )


def _collect_stageable_files(studio_path: Path) -> list[Path]:
    found: list[Path] = []
    for name in REQUIRED_ROOT_FILES:
        src = studio_path / name
        if src.is_file():
            found.append(src)
    for subdir_name in STAGE_SUBDIRS:
        subdir = studio_path / subdir_name
        if not subdir.is_dir():
            continue
        for entry in sorted(subdir.rglob("*")):
            if not entry.is_file():
                continue
            rel = entry.relative_to(studio_path)
            if _is_skipped_entry(rel.parts):
                continue
            found.append(entry)
    return sorted(found, key=lambda p: p.relative_to(studio_path).as_posix())


def validate_studio_dir(
    studio_dir: Path | str,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
) -> list[Path]:
    """Validate SPA studio output before staging and return publishable files."""
    studio_path = Path(studio_dir)
    if not studio_path.is_dir():
        raise ValueError(f"Studio directory does not exist or is not a directory: {studio_path}")

    missing = [rel for rel in _required_rel_paths() if not (studio_path / rel).is_file()]
    if missing:
        raise ValueError(
            f"Missing required SPA file(s) in {studio_path}: {', '.join(missing)}"
        )

    if (studio_path / "404.html").exists():
        raise ValueError(
            f"Forbidden top-level 404.html found in {studio_path} (breaks Cloudflare Pages SPA fallback)."
        )

    extra_html = sorted(
        p.name
        for p in studio_path.iterdir()
        if p.is_file() and p.suffix.lower() == ".html" and p.name != "index.html"
    )
    if extra_html:
        raise ValueError(
            f"Unexpected legacy top-level HTML file(s) in {studio_path}: {', '.join(extra_html)}"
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

    gm_path = studio_path / "data" / "global_monitors.json"
    gm_size = gm_path.stat().st_size
    if gm_size >= MAX_GLOBAL_MONITORS_JSON_BYTES:
        raise ValueError(
            f"data/global_monitors.json exceeds {MAX_GLOBAL_MONITORS_JSON_BYTES:,} byte budget ({gm_size:,} bytes)"
        )

    parsed_data: dict[str, object] = {}
    all_json_paths = (
        "data/manifest.json",
        "data/methodology.json",
        "data/global_monitors.json",
        *(f"data/categories/{slug}.json" for slug in EXPECTED_CATEGORY_SLUGS),
    )
    for rel_json in all_json_paths:
        jp = studio_path / rel_json
        try:
            obj = json.loads(jp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid JSON in {rel_json}: {exc}") from exc
        if not isinstance(obj, dict):
            raise ValueError(f"Expected JSON object in {rel_json}, got {type(obj).__name__}")
        parsed_data[rel_json] = obj

    manifest = parsed_data["data/manifest.json"]
    expected_count = len(EXPECTED_CATEGORY_SLUGS)
    if manifest.get("category_count") != expected_count:
        raise ValueError(
            f"manifest.json category_count mismatch: got {manifest.get('category_count')!r}, expected {expected_count}"
        )
    cats = manifest.get("categories")
    if not isinstance(cats, list) or len(cats) != expected_count:
        got_len = len(cats) if isinstance(cats, list) else type(cats).__name__
        raise ValueError(
            f"manifest.json categories length mismatch: got {got_len!r}, expected {expected_count}"
        )

    return _collect_stageable_files(studio_path)


def stage_publish_dir(studio_dir: Path | str, staging_dir: Path | str) -> list[Path]:
    """Copy clean SPA tree (`index.html`, `_redirects`, `_headers`, `robots.txt`, `assets/`, `data/`)."""
    studio_path = Path(studio_dir)
    staging_path = Path(staging_dir)
    staging_path.mkdir(parents=True, exist_ok=True)

    staged: list[Path] = []
    for src in _collect_stageable_files(studio_path):
        rel = src.relative_to(studio_path)
        dst = staging_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        staged.append(dst)

    return sorted(staged, key=lambda p: p.relative_to(staging_path).as_posix())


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
        description="Build, verify, and publish studio/ SPA bundle to an orphan deploy branch."
    )
    parser.add_argument(
        "--with-global",
        action="store_true",
        help="Rebuild global_monitors.json (and meta) via global_monitors.py --offline before build_studio.py.",
    )
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="Skip running global_monitors.py / build_studio.py.",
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
        help=f"Path to generated studio SPA directory (default: {DEFAULT_STUDIO_DIR}).",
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
            if args.with_global:
                print(
                    f"[1/5] Rebuilding global monitors via {sys.executable} global_monitors.py --offline ..."
                )
                subprocess.run(
                    [sys.executable, "global_monitors.py", "--offline"],
                    cwd=repo_root,
                    check=True,
                )
            print(f"[1/5] Building studio via {sys.executable} build_studio.py ...")
            subprocess.run([sys.executable, "build_studio.py"], cwd=repo_root, check=True)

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
            print(f"[4/5] Staging SPA bundle into {staging_dir} ...")
            stage_publish_dir(studio_dir, staging_dir)
            stats = compute_bundle_stats(staging_dir)

            message = args.message
            if not message:
                stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                message = (
                    f"Deploy studio SPA snapshot ({stamp}) — "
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
