import contextlib
import gzip
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import publish

SAMPLE_ASSET_VER = "0123456789"
SAMPLE_HTML = (
    f"<!doctype html><html><head>"
    f'<link rel="stylesheet" href="/assets/theme.css?v={SAMPLE_ASSET_VER}">'
    f'<link rel="stylesheet" href="/assets/app.css?v={SAMPLE_ASSET_VER}">'
    f'<script type="module" src="/assets/app.js?v={SAMPLE_ASSET_VER}"></script>'
    f"</head><body>ok</body></html>"
).encode("utf-8")
SAMPLE_JSON = b'{"ok":true,"items":[]}'
SAMPLE_MANIFEST_JSON = json.dumps(
    {
        "asset_version": SAMPLE_ASSET_VER,
        "category_count": len(publish.EXPECTED_CATEGORY_SLUGS),
        "categories": [{"slug": slug} for slug in publish.EXPECTED_CATEGORY_SLUGS],
    },
    separators=(",", ":"),
).encode("utf-8")
SAMPLE_ASSET = b"/* asset */\n"
SAMPLE_METHODOLOGY_JSON = json.dumps(
    {slug: {"criteria": []} for slug in publish.EXPECTED_CATEGORY_SLUGS},
    separators=(",", ":"),
).encode("utf-8")
SAMPLE_REDIRECTS = b"/gpus.html /gpus 301\n/global_monitors.html /monitors 301\n"
SAMPLE_HEADERS = (
    b"/*\n"
    b"  X-Content-Type-Options: nosniff\n"
    b"  X-Frame-Options: DENY\n"
    b"  Content-Security-Policy: default-src 'self'; script-src 'self'\n"
    b"\n"
    b"/index.html\n"
    b"  Cache-Control: public, max-age=0, must-revalidate\n"
)
SAMPLE_ROBOTS = b"User-agent: *\nAllow: /\n"


def _create_valid_studio(studio_dir: Path) -> None:
    studio_dir.mkdir(parents=True, exist_ok=True)
    (studio_dir / "index.html").write_bytes(SAMPLE_HTML)
    (studio_dir / "_redirects").write_bytes(SAMPLE_REDIRECTS)
    (studio_dir / "_headers").write_bytes(SAMPLE_HEADERS)
    (studio_dir / "robots.txt").write_bytes(SAMPLE_ROBOTS)

    assets_dir = studio_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    for name in publish.EXPECTED_ASSET_FILES:
        (assets_dir / name).write_bytes(SAMPLE_ASSET)

    data_dir = studio_dir / "data"
    cat_dir = data_dir / "categories"
    cat_dir.mkdir(parents=True, exist_ok=True)
    for name in publish.REQUIRED_DATA_FILES:
        if name == "manifest.json":
            payload = SAMPLE_MANIFEST_JSON
        elif name == "methodology.json":
            payload = SAMPLE_METHODOLOGY_JSON
        else:
            payload = SAMPLE_JSON
        (data_dir / name).write_bytes(payload)
    for slug in publish.EXPECTED_CATEGORY_SLUGS:
        (cat_dir / f"{slug}.json").write_bytes(SAMPLE_JSON)
    fn_dir = studio_dir / "functions" / "api"
    fn_dir.mkdir(parents=True, exist_ok=True)
    cats_js = json.dumps(list(publish.EXPECTED_CATEGORY_SLUGS))
    (fn_dir / "report.js").write_text(
        f"const ALLOWED_CATEGORIES = new Set({cats_js});\n"
        "export async function onRequestPost() { return new Response('{}'); }\n",
        encoding="utf-8",
    )


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        text=True,
        capture_output=True,
    )
    return proc.stdout.strip()


def _init_temp_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "README.md").write_text("initial\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "initial commit")


class TestPublishValidation(unittest.TestCase):
    def test_expected_spa_manifest_counts_and_uniqueness(self):
        self.assertEqual(len(publish.EXPECTED_CATEGORY_SLUGS), 25)
        self.assertEqual(len(set(publish.EXPECTED_CATEGORY_SLUGS)), 25)
        self.assertNotIn("global_monitors", publish.EXPECTED_CATEGORY_SLUGS)
        self.assertEqual(len(publish.EXPECTED_ASSET_FILES), 7)
        self.assertEqual(len(set(publish.EXPECTED_ASSET_FILES)), 7)
        self.assertNotIn("monitors-db.js", publish.EXPECTED_ASSET_FILES)
        self.assertEqual(
            set(publish.REQUIRED_ROOT_FILES),
            {"index.html", "_redirects", "_headers", "robots.txt"},
        )
        self.assertEqual(
            set(publish.REQUIRED_DATA_FILES),
            {"manifest.json", "methodology.json"},
        )
        for legacy in ("global_monitors.json", "monitors-db.js"):
            self.assertTrue(
                any(legacy in p for p in publish.FORBIDDEN_LEGACY_PATHS),
                f"{legacy} must be a forbidden legacy path",
            )

    def test_valid_studio_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            studio = Path(tmp) / "studio"
            _create_valid_studio(studio)
            files = publish.validate_studio_dir(studio)
            # 4 root + 7 assets + 2 data root + 25 categories + 1 function = 39 files
            self.assertEqual(len(files), 39)

    def test_missing_required_files_raise(self):
        missing_targets = (
            "index.html",
            "_redirects",
            "_headers",
            "robots.txt",
            "assets/app.js",
            "data/manifest.json",
            "data/methodology.json",
            "data/categories/monitors.json",
            "data/categories/meat_grinders.json",
        )
        for rel in missing_targets:
            with self.subTest(missing=rel):
                with tempfile.TemporaryDirectory() as tmp:
                    studio = Path(tmp) / "studio"
                    _create_valid_studio(studio)
                    (studio / rel).unlink()
                    with self.assertRaisesRegex(ValueError, Path(rel).name):
                        publish.validate_studio_dir(studio)

    def test_404_and_legacy_root_html_raise(self):
        for bad_name in ("404.html", "gpus.html", "global_monitors.html", "laptops.html"):
            with self.subTest(bad_name=bad_name):
                with tempfile.TemporaryDirectory() as tmp:
                    studio = Path(tmp) / "studio"
                    _create_valid_studio(studio)
                    (studio / bad_name).write_bytes(SAMPLE_HTML)
                    with self.assertRaisesRegex(ValueError, bad_name):
                        publish.validate_studio_dir(studio)

    def test_probe_and_shot_temp_files_raise(self):
        for rel in (
            "_probe_test.html",
            "_shot_mobile.png",
            "assets/_probe_asset.js",
            "data/_shot_nested.png",
            "tmp/_shot_deep.png",
        ):
            with self.subTest(temp_rel=rel):
                with tempfile.TemporaryDirectory() as tmp:
                    studio = Path(tmp) / "studio"
                    _create_valid_studio(studio)
                    target = studio / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(b"temp")
                    with self.assertRaisesRegex(ValueError, rel):
                        publish.validate_studio_dir(studio)

    def test_oversized_file_raises_and_exact_limit_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            studio = Path(tmp) / "studio"
            _create_valid_studio(studio)
            target = studio / "data" / "categories" / "cpus.json"
            base = b'{"ok":true}'
            padded_exact = base + b" " * (1024 - len(base))
            target.write_bytes(padded_exact)
            # Exact limit passes.
            publish.validate_studio_dir(studio, max_file_bytes=1024)
            # Exceeding limit by 1 byte fails.
            target.write_bytes(padded_exact + b" ")
            with self.assertRaisesRegex(ValueError, "cpus.json"):
                publish.validate_studio_dir(studio, max_file_bytes=1024)

    def test_forbidden_legacy_global_monitors_paths_raise(self):
        for rel, payload in (
            ("data/global_monitors.json", b'{"records":[]}'),
            ("assets/monitors-db.js", b"/* legacy */"),
        ):
            with self.subTest(legacy=rel):
                with tempfile.TemporaryDirectory() as tmp:
                    studio = Path(tmp) / "studio"
                    _create_valid_studio(studio)
                    (studio / rel).write_bytes(payload)
                    with self.assertRaisesRegex(ValueError, Path(rel).name):
                        publish.validate_studio_dir(studio)

    def test_methodology_keys_must_match_25_categories_exactly(self):
        for mutate in ("drop_one", "add_global_monitors"):
            with self.subTest(mutate=mutate):
                with tempfile.TemporaryDirectory() as tmp:
                    studio = Path(tmp) / "studio"
                    _create_valid_studio(studio)
                    meth_path = studio / "data" / "methodology.json"
                    meth = json.loads(meth_path.read_text(encoding="utf-8"))
                    if mutate == "drop_one":
                        meth.pop("kettles")
                    else:
                        meth["global_monitors"] = {"criteria": []}
                    meth_path.write_text(json.dumps(meth), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "methodology.json keys mismatch"):
                        publish.validate_studio_dir(studio)

    def test_manifest_category_count_must_be_25(self):
        with tempfile.TemporaryDirectory() as tmp:
            studio = Path(tmp) / "studio"
            _create_valid_studio(studio)
            man_path = studio / "data" / "manifest.json"
            man = json.loads(man_path.read_text(encoding="utf-8"))
            man["category_count"] = 17
            man_path.write_text(json.dumps(man), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "category_count"):
                publish.validate_studio_dir(studio)

    def test_cli_has_no_with_global_flag(self):
        args = publish._parse_args([])
        self.assertFalse(hasattr(args, "with_global"))
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                publish._parse_args(["--with-global"])

    def test_invalid_json_raises(self):
        for rel in (
            "data/manifest.json",
            "data/methodology.json",
            "data/categories/gpus.json",
        ):
            with self.subTest(bad_json=rel):
                with tempfile.TemporaryDirectory() as tmp:
                    studio = Path(tmp) / "studio"
                    _create_valid_studio(studio)
                    (studio / rel).write_text("{broken json", encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, Path(rel).name):
                        publish.validate_studio_dir(studio)


class TestPublishStagingAndStats(unittest.TestCase):
    def test_stage_publish_dir_recursive_preserves_metadata_and_skips_junk(self):
        with tempfile.TemporaryDirectory() as tmp:
            studio = Path(tmp) / "studio"
            staging = Path(tmp) / "staging"
            _create_valid_studio(studio)

            # Add junk that must NOT be staged
            (studio / ".hidden.html").write_text("secret", encoding="utf-8")
            (studio / "notes.txt").write_text("ignore me", encoding="utf-8")
            (studio / "legacy.html").write_text("ignore me", encoding="utf-8")
            (studio / "assets" / ".DS_Store").write_bytes(b"junk")
            (studio / "assets" / "__pycache__").mkdir()
            (studio / "assets" / "__pycache__" / "x.pyc").write_bytes(b"pyc")
            (studio / "data" / ".secret.json").write_text("{}", encoding="utf-8")
            (studio / "data" / "__pycache__").mkdir()
            (studio / "data" / "__pycache__" / "y.pyc").write_bytes(b"pyc")
            (studio / "data" / "_probe_tmp.json").write_text("{}", encoding="utf-8")
            (studio / "data" / "categories" / "_shot_x.png").write_bytes(b"png")
            (studio / "subdir").mkdir()
            (studio / "subdir" / "junk.html").write_text("nested junk", encoding="utf-8")

            publish.stage_publish_dir(studio, staging)

            staged_files = sorted(
                p.relative_to(staging).as_posix() for p in staging.rglob("*") if p.is_file()
            )
            expected = sorted(
                [
                    *publish.REQUIRED_ROOT_FILES,
                    *(f"assets/{name}" for name in publish.EXPECTED_ASSET_FILES),
                    *(f"data/{name}" for name in publish.REQUIRED_DATA_FILES),
                    *(f"data/categories/{slug}.json" for slug in publish.EXPECTED_CATEGORY_SLUGS),
                    "functions/api/report.js",
                ]
            )
            self.assertEqual(staged_files, expected)

            # Generated Cloudflare metadata preserved verbatim
            self.assertEqual((staging / "_headers").read_bytes(), SAMPLE_HEADERS)
            self.assertEqual((staging / "_redirects").read_bytes(), SAMPLE_REDIRECTS)
            self.assertEqual((staging / "robots.txt").read_bytes(), SAMPLE_ROBOTS)

    def test_compute_bundle_stats_recursive_metrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "bundle"
            (bundle / "assets").mkdir(parents=True)
            (bundle / "data" / "categories").mkdir(parents=True)
            small = b"hello world"
            large = b"kaspi benchmark json " * 500
            (bundle / "index.html").write_bytes(small)
            (bundle / "assets" / "app.js").write_bytes(b"console.log(1);")
            (bundle / "data" / "categories" / "gpus.json").write_bytes(large)

            stats = publish.compute_bundle_stats(bundle)
            mid = b"console.log(1);"
            expected_raw = len(small) + len(mid) + len(large)
            expected_gzip = sum(
                len(gzip.compress(chunk, compresslevel=6, mtime=0)) for chunk in (small, mid, large)
            )
            self.assertEqual(stats["file_count"], 3)
            self.assertEqual(stats["total_raw_bytes"], expected_raw)
            self.assertEqual(stats["total_gzip_bytes"], expected_gzip)
            self.assertAlmostEqual(stats["total_raw_mb"], expected_raw / (1024 * 1024))
            self.assertAlmostEqual(stats["total_gzip_mb"], expected_gzip / (1024 * 1024))
            self.assertEqual(stats["largest_file"], "data/categories/gpus.json")
            self.assertEqual(stats["largest_raw_bytes"], len(large))
            self.assertEqual(
                stats["largest_gzip_bytes"],
                len(gzip.compress(large, compresslevel=6, mtime=0)),
            )
            self.assertAlmostEqual(stats["largest_raw_mb"], len(large) / (1024 * 1024))
            self.assertAlmostEqual(
                stats["largest_gzip_kb"],
                len(gzip.compress(large, compresslevel=6, mtime=0)) / 1024,
            )


class TestOrphanCommit(unittest.TestCase):
    def test_create_orphan_commit_stays_single_commit_and_leaves_workspace_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            staging1 = Path(tmp) / "staging1"
            staging2 = Path(tmp) / "staging2"
            _init_temp_repo(repo)

            # Dirty working tree (tracked modification + staged change + untracked file).
            (repo / "README.md").write_text("dirty edit\n", encoding="utf-8")
            (repo / "staged.txt").write_text("staged\n", encoding="utf-8")
            _git(repo, "add", "staged.txt")
            (repo / "untracked.txt").write_text("keep me\n", encoding="utf-8")

            status_before = _git(repo, "status", "--porcelain")
            diff_before = _git(repo, "diff")
            cached_diff_before = _git(repo, "diff", "--cached")
            main_sha_before = _git(repo, "rev-parse", "main")
            index_bytes_before = (repo / ".git" / "index").read_bytes()

            (staging1 / "assets").mkdir(parents=True)
            (staging1 / "data").mkdir(parents=True)
            (staging1 / "index.html").write_text("v1", encoding="utf-8")
            (staging1 / "_redirects").write_text("/gpus.html /gpus 301\n", encoding="utf-8")
            (staging1 / "_headers").write_text("/*\n  X-Content-Type-Options: nosniff\n", encoding="utf-8")
            (staging1 / "assets" / "app.js").write_text("/* v1 */", encoding="utf-8")
            (staging1 / "data" / "manifest.json").write_text('{"v":1}', encoding="utf-8")

            sha1 = publish.create_orphan_commit(repo, staging1, "deploy", "snapshot 1")
            self.assertEqual(_git(repo, "rev-list", "--count", "deploy"), "1")
            self.assertEqual(_git(repo, "show", "-s", "--format=%P", "deploy"), "")
            self.assertEqual(_git(repo, "show", "deploy:index.html"), "v1")
            self.assertEqual(_git(repo, "show", "deploy:assets/app.js"), "/* v1 */")
            self.assertEqual(_git(repo, "show", "deploy:data/manifest.json"), '{"v":1}')

            # Run a second time: must still be a single orphan commit with updated content.
            (staging2 / "assets").mkdir(parents=True)
            (staging2 / "index.html").write_text("v2", encoding="utf-8")
            (staging2 / "assets" / "app.js").write_text("/* v2 */", encoding="utf-8")
            sha2 = publish.create_orphan_commit(repo, staging2, "deploy", "snapshot 2")

            self.assertNotEqual(sha1, sha2)
            self.assertEqual(_git(repo, "rev-list", "--count", "deploy"), "1")
            self.assertEqual(_git(repo, "show", "-s", "--format=%P", "deploy"), "")
            self.assertEqual(_git(repo, "show", "deploy:index.html"), "v2")
            self.assertEqual(_git(repo, "show", "deploy:assets/app.js"), "/* v2 */")
            self.assertEqual(
                sorted(_git(repo, "ls-tree", "-r", "--name-only", "deploy").splitlines()),
                ["assets/app.js", "index.html"],
            )

            # Current branch, index, and working tree must be completely untouched.
            self.assertEqual(_git(repo, "symbolic-ref", "--short", "HEAD"), "main")
            self.assertEqual(_git(repo, "rev-parse", "main"), main_sha_before)
            self.assertEqual(_git(repo, "status", "--porcelain"), status_before)
            self.assertEqual(_git(repo, "diff"), diff_before)
            self.assertEqual(_git(repo, "diff", "--cached"), cached_diff_before)
            self.assertEqual((repo / ".git" / "index").read_bytes(), index_bytes_before)

    def test_refuses_to_overwrite_checked_out_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            staging = Path(tmp) / "staging"
            _init_temp_repo(repo)
            staging.mkdir()
            (staging / "index.html").write_text("nope", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "currently checked-out branch"):
                publish.create_orphan_commit(repo, staging, "main", "should fail")


if __name__ == "__main__":
    unittest.main()
