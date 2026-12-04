"""Contracts for CI workflow triggers, concurrency, caching, and test sharding."""
from pathlib import Path
import tempfile
import unittest

from scripts.ci.test_shards import (
    BROWSER_MODULES,
    compute_suite_plan,
    verify_coverage,
)

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_DIR = ROOT / ".github" / "workflows"


class CiShardingAndWorkflowTests(unittest.TestCase):
    def test_offline_shards_cover_all_discovered_tests_without_overlap(self):
        summary = verify_coverage(
            suite="offline",
            total_shards=3,
            exclude_groups=("browser",),
        )
        self.assertEqual(summary["total_modules"], len(list((ROOT / "scrapper/tests").glob("test_*.py"))))
        self.assertEqual(sum(summary["shard_counts"]) + summary["groups"]["browser"], summary["total_modules"])
        all_modules, shards, groups = compute_suite_plan(
            suite="offline",
            total_shards=3,
            exclude_groups=("browser",),
        )
        flat = [m for b in shards for m in b] + groups["browser"]
        self.assertEqual(sorted(flat), sorted(all_modules))
        for mod in BROWSER_MODULES:
            if mod in all_modules:
                self.assertIn(mod, groups["browser"])

    def test_postgresql_shards_cover_all_postgresql_tests_without_overlap(self):
        summary = verify_coverage(
            suite="postgresql",
            total_shards=3,
            pattern="test_postgresql*.py",
        )
        pg_files = list((ROOT / "scrapper/tests").glob("test_postgresql*.py"))
        self.assertEqual(summary["total_modules"], len(pg_files))
        self.assertEqual(sum(summary["shard_counts"]), len(pg_files))

    def test_new_test_file_is_automatically_assigned_to_a_shard(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            for name in ("test_alpha.py", "test_beta.py", "test_new_unweighted.py"):
                (tmp_dir / name).write_text("", encoding="utf-8")
            summary = verify_coverage(
                suite="offline",
                total_shards=3,
                tests_dir=tmp_dir,
            )
            self.assertEqual(summary["total_modules"], 3)
            _, shards, _ = compute_suite_plan(
                suite="offline",
                total_shards=3,
                tests_dir=tmp_dir,
            )
            assigned = [m for b in shards for m in b]
            self.assertIn("test_new_unweighted", assigned)

    def test_workflows_avoid_duplicate_branch_pushes_and_cancel_superseded_runs(self):
        for name in (
            "postgresql.yml",
            "migration-lineage.yml",
            "ml-readiness.yml",
            "security-audit.yml",
        ):
            content = (WORKFLOW_DIR / name).read_text(encoding="utf-8")
            with self.subTest(workflow=name):
                self.assertIn("concurrency:", content)
                self.assertIn("cancel-in-progress: true", content)
                self.assertIn(
                    "group: ${{ github.workflow }}-${{ github.event_name }}-${{ github.event.pull_request.number || github.ref }}",
                    content,
                )
                self.assertIn("branches: [main]", content)
                self.assertNotIn("paths:", content)
                self.assertNotIn("paths-ignore:", content)

    def test_required_branch_protection_job_names_and_pip_caching_preserved(self):
        ml = (WORKFLOW_DIR / "ml-readiness.yml").read_text(encoding="utf-8")
        self.assertIn("  offline-contract:", ml)
        self.assertIn("cache: pip", ml)
        self.assertIn("scrapper/requirements.test.lock", ml)

        pg = (WORKFLOW_DIR / "postgresql.yml").read_text(encoding="utf-8")
        self.assertIn("  postgresql-contract:", pg)
        self.assertIn("cache: pip", pg)
        self.assertIn("scrapper/requirements.postgresql.txt", pg)
        self.assertIn("ensure_pg16_clients.sh", pg)

        lineage = (WORKFLOW_DIR / "migration-lineage.yml").read_text(encoding="utf-8")
        self.assertIn("  migration-lineage:", lineage)


if __name__ == "__main__":
    unittest.main()
