#!/usr/bin/env python3
"""Deterministic, duration-balanced test sharding for GitHub Actions CI.

Guarantees that every discovered test module in ``scrapper/tests`` is assigned
to exactly one shard so no test silently disappears when CI runs in parallel.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
TESTS_DIR = ROOT / "scrapper" / "tests"

# Browser/Playwright modules run in the dedicated browser regression job so the
# remaining offline shards do not need Chromium installed.
BROWSER_MODULES = frozenset({
    "test_automatic_rating_browser",
    "test_browser_host_requests",
    "test_browser_rating_bridge_protocol",
    "test_browser_rating_content_ownership",
    "test_browser_rating_host_config",
    "test_browser_rating_host_ownership",
    "test_browser_rating_ledger_ownership",
    "test_browser_rating_monitor",
    "test_browser_rating_publisher_ownership",
    "test_browser_rating_recovery",
    "test_bse_browser_integration",
    "test_bse_browser_results",
    "test_credit_rating_acquisition",
    "test_runtime_capabilities",
    "test_scraper_browser_lifecycle",
    "test_worker_lifecycle",
})

# Measured durations (seconds) from PR #124 CI runs (47271063081 / 47271056835).
# Unlisted or newly added modules receive DEFAULT_WEIGHT and are still sharded.
DEFAULT_WEIGHT = 1.0

OFFLINE_WEIGHTS: dict[str, float] = {
    "test_alternate_source_ownership": 3.11,
    "test_ar022_access_block": 1.73,
    "test_ar02_snapshot_dates": 3.88,
    "test_c043_schema_compatibility": 1.54,
    "test_claim_fencing": 1.18,
    "test_cli_facade": 1.83,
    "test_collection_coordinator": 14.00,
    "test_collection_scope": 3.30,
    "test_d02_document_downloader": 5.96,
    "test_d03_document_extraction": 8.78,
    "test_d04_credit_rating_normalization": 3.54,
    "test_d05_official_transcript": 4.93,
    "test_d07_machine_transcription": 4.00,
    "test_d08_document_quality": 3.05,
    "test_d09_artifact_reconciliation": 6.11,
    "test_da06_d09_repair": 2.37,
    "test_da06_recovery_attachment": 4.38,
    "test_da06_recovery_registry": 1.18,
    "test_document_download_queue": 11.59,
    "test_document_download_recovery": 2.01,
    "test_document_evidence_interface": 2.59,
    "test_document_processing_work": 4.88,
    "test_document_processing_worker": 16.04,
    "test_download_history_fallback": 3.13,
    "test_e01_exchange_universe": 13.46,
    "test_e02_snapshot_guard": 12.02,
    "test_e03_dataset_registry": 1.79,
    "test_e04_mii_universe": 4.89,
    "test_e05_reconciliation_report": 7.33,
    "test_e06_scheduler": 19.85,
    "test_exchange_coordinator": 12.52,
    "test_exchange_reference_import": 7.84,
    "test_exchange_workflow": 2.06,
    "test_failed_download_ownership": 2.84,
    "test_final_acquisition_gate": 9.39,
    "test_financial_coverage_audit": 4.20,
    "test_generic_executor": 2.50,
    "test_host_request_executors": 39.51,
    "test_local_document_campaign": 8.06,
    "test_long_job_ownership": 5.88,
    "test_m01_import_mf": 1.37,
    "test_m02_ppfas_workbook": 2.76,
    "test_m03_holdings_normalization": 3.53,
    "test_m04_scheme_acceptance": 6.79,
    "test_m05_month_changes": 1.60,
    "test_m06_stock_features": 1.19,
    "test_m08_generalization": 9.54,
    "test_m09_mfdata_crosscheck": 1.55,
    "test_market_live": 2.74,
    "test_p02_pilot": 2.48,
    "test_p03_trendlyne_pilot": 3.02,
    "test_period_recovery_sweep": 3.85,
    "test_periodic_coordinator": 16.39,
    "test_phase4_automatic_processing": 4.35,
    "test_phase4_discovery_selection": 2.79,
    "test_phase4_routine": 17.65,
    "test_postgresql_transfer": 10.28,
    "test_processing_campaign": 7.81,
    "test_quality_report": 2.57,
    "test_quarter_document_contract": 1.58,
    "test_quarter_processing_role": 6.95,
    "test_queue_identity_recovery": 3.57,
    "test_rating_worker_instances": 11.72,
    "test_recovery_attempt_ownership": 2.70,
    "test_recovery_candidate_ownership": 2.30,
    "test_recovery_reconciliation_ownership": 3.60,
    "test_result_document_freshness": 2.06,
    "test_result_polling": 3.59,
    "test_retry_role_health": 2.61,
    "test_screener_discovery": 6.08,
    "test_screener_host_requests": 10.65,
    "test_screener_inline_peers": 4.23,
    "test_screener_period_coverage": 15.57,
    "test_screener_vertical": 28.40,
    "test_sqlite_usage_inventory": 38.47,
    "test_transcript_recording_fallback": 5.46,
    "test_trendlyne_t01": 4.91,
    "test_view": 9.24,
}

POSTGRESQL_WEIGHTS: dict[str, float] = {
    "test_postgresql_acquisition_gate": 61.37,
    "test_postgresql_application": 22.37,
    "test_postgresql_backend": 10.06,
    "test_postgresql_backup": 0.87,
    "test_postgresql_benchmark": 20.05,
    "test_postgresql_candle_inventory": 4.36,
    "test_postgresql_candle_runtime": 8.23,
    "test_postgresql_configuration": 56.75,
    "test_postgresql_consumers": 47.86,
    "test_postgresql_cutover_evidence": 1.68,
    "test_postgresql_document_audits": 11.25,
    "test_postgresql_document_repositories": 21.30,
    "test_postgresql_exchange_handoff": 9.43,
    "test_postgresql_exchange_tasks": 20.03,
    "test_postgresql_extraction": 27.80,
    "test_postgresql_financial_diagnostics": 37.53,
    "test_postgresql_financial_repositories": 9.56,
    "test_postgresql_live_store": 36.70,
    "test_postgresql_mf_repositories": 22.57,
    "test_postgresql_observations": 37.51,
    "test_postgresql_operations": 41.09,
    "test_postgresql_permissions": 16.12,
    "test_postgresql_runtime_workflows": 32.76,
    "test_postgresql_schema": 42.99,
    "test_postgresql_source_text": 1.85,
    "test_postgresql_transfer": 63.10,
    "test_postgresql_workers": 8.99,
}

SUITE_CONFIGS = {
    "offline": {
        "default_pattern": "test_*.py",
        "weights": OFFLINE_WEIGHTS,
        "groups": {"browser": BROWSER_MODULES},
    },
    "postgresql": {
        "default_pattern": "test_postgresql*.py",
        "weights": POSTGRESQL_WEIGHTS,
        "groups": {},
    },
}


def discover_modules(tests_dir: Path = TESTS_DIR, pattern: str = "test_*.py") -> list[str]:
    """Return sorted top-level test module stems matching ``pattern``."""
    return sorted(p.stem for p in tests_dir.glob(pattern) if p.is_file())


def partition_modules(
    modules: list[str],
    total_shards: int,
    weights: dict[str, float],
) -> list[list[str]]:
    """Assign ``modules`` across ``total_shards`` using LPT bin packing."""
    if total_shards < 1:
        raise ValueError("total_shards must be >= 1")
    buckets: list[list[str]] = [[] for _ in range(total_shards)]
    loads = [0.0] * total_shards
    ordered = sorted(
        modules,
        key=lambda mod: (-weights.get(mod, DEFAULT_WEIGHT), mod),
    )
    for mod in ordered:
        idx = min(range(total_shards), key=lambda i: (loads[i], len(buckets[i]), i))
        buckets[idx].append(mod)
        loads[idx] += weights.get(mod, DEFAULT_WEIGHT)
    return [sorted(bucket) for bucket in buckets]


def compute_suite_plan(
    suite: str,
    total_shards: int,
    pattern: str | None = None,
    tests_dir: Path = TESTS_DIR,
    exclude_groups: tuple[str, ...] = (),
) -> tuple[list[str], list[list[str]], dict[str, list[str]]]:
    """Compute full coverage plan: (all_modules, shard_lists, group_lists)."""
    cfg = SUITE_CONFIGS[suite]
    effective_pattern = pattern or cfg["default_pattern"]
    all_modules = discover_modules(tests_dir=tests_dir, pattern=effective_pattern)
    all_set = set(all_modules)

    excluded: set[str] = set()
    groups: dict[str, list[str]] = {}
    for group_name in exclude_groups:
        group_set = cfg["groups"].get(group_name)
        if group_set is None:
            raise ValueError(f"Unknown group {group_name!r} for suite {suite!r}")
        matched = sorted(group_set & all_set)
        groups[group_name] = matched
        excluded.update(matched)

    remaining = [m for m in all_modules if m not in excluded]
    shards = partition_modules(remaining, total_shards, cfg["weights"])
    return all_modules, shards, groups


def verify_coverage(
    suite: str,
    total_shards: int,
    pattern: str | None = None,
    tests_dir: Path = TESTS_DIR,
    exclude_groups: tuple[str, ...] = (),
) -> dict[str, object]:
    """Assert every discovered module appears in exactly one shard or group."""
    all_modules, shards, groups = compute_suite_plan(
        suite=suite,
        total_shards=total_shards,
        pattern=pattern,
        tests_dir=tests_dir,
        exclude_groups=exclude_groups,
    )
    seen: list[str] = []
    for bucket in shards:
        seen.extend(bucket)
    for matched in groups.values():
        seen.extend(matched)

    if len(seen) != len(set(seen)):
        dups = sorted(m for m in set(seen) if seen.count(m) > 1)
        raise AssertionError(f"Duplicate modules across shards/groups: {dups}")
    missing = sorted(set(all_modules) - set(seen))
    extra = sorted(set(seen) - set(all_modules))
    if missing or extra:
        raise AssertionError(f"Shard coverage mismatch: missing={missing}, extra={extra}")

    weights = SUITE_CONFIGS[suite]["weights"]
    shard_loads = [
        round(sum(weights.get(m, DEFAULT_WEIGHT) for m in bucket), 2)
        for bucket in shards
    ]
    return {
        "suite": suite,
        "total_modules": len(all_modules),
        "total_shards": total_shards,
        "shard_counts": [len(b) for b in shards],
        "shard_estimated_seconds": shard_loads,
        "groups": {k: len(v) for k, v in groups.items()},
    }


def run_modules(modules: list[str], verbose: bool = True) -> int:
    """Execute unittest over ``scrapper.tests.<mod>`` and return process exit code."""
    if not modules:
        print("FAIL: shard resolved to zero test modules", file=sys.stderr)
        return 1
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    names = [f"scrapper.tests.{mod}" for mod in modules]
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    runner = unittest.TextTestRunner(verbosity=2 if verbose else 1)
    result = runner.run(suite)
    if result.testsRun == 0:
        print("FAIL: shard ran zero test cases", file=sys.stderr)
        return 1
    return 0 if result.wasSuccessful() else 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd in ("run", "verify-coverage", "list"):
        p = sub.add_parser(cmd)
        p.add_argument("--suite", choices=tuple(SUITE_CONFIGS), required=True)
        p.add_argument("-p", "--pattern", default=None)
        p.add_argument("--total-shards", type=int, default=3)
        p.add_argument("--exclude-group", action="append", default=[])
        if cmd == "run":
            p.add_argument("--shard", type=int, default=None)
            p.add_argument("--group", default=None)
            p.add_argument("-v", "--verbose", action="store_true")

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    exclude_groups = tuple(args.exclude_group)
    if args.command == "verify-coverage":
        summary = verify_coverage(
            suite=args.suite,
            total_shards=args.total_shards,
            pattern=args.pattern,
            exclude_groups=exclude_groups,
        )
        print(summary)
        return 0

    _, shards, groups = compute_suite_plan(
        suite=args.suite,
        total_shards=args.total_shards,
        pattern=args.pattern,
        exclude_groups=exclude_groups,
    )
    if args.command == "list":
        weights = SUITE_CONFIGS[args.suite]["weights"]
        for i, bucket in enumerate(shards):
            est = sum(weights.get(m, DEFAULT_WEIGHT) for m in bucket)
            print(f"shard {i}: {len(bucket)} modules (~{est:.1f}s)")
        for gname, mods in groups.items():
            print(f"group {gname}: {len(mods)} modules")
        return 0

    if args.group is not None:
        if args.group not in groups:
            raise SystemExit(f"Group {args.group!r} must also be listed in --exclude-group")
        target = groups[args.group]
    elif args.shard is not None:
        if not (0 <= args.shard < args.total_shards):
            raise SystemExit(f"--shard must be in [0, {args.total_shards})")
        target = shards[args.shard]
    else:
        raise SystemExit("run requires either --shard or --group")

    return run_modules(target, verbose=args.verbose)


if __name__ == "__main__":
    raise SystemExit(main())
