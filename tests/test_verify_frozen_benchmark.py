"""Automated unit and data-quality tests for scripts/verify_frozen_benchmark.py."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from config.settings import METADATA_DIR, PROCESSED_DATA_DIR, RAW_DATA_DIR
from scripts.verify_frozen_benchmark import (
    DEFAULT_ACTUAL_FILENAME,
    DEFAULT_FORECAST_FILENAME,
    format_text_report,
    inspect_calendar_utc_vs_local,
    inspect_manifests_and_raw_xml,
    main,
    run_verification,
)


class TestVerifyFrozenBenchmark(unittest.TestCase):
    """Focused checks for offline verification logic and tracked dataset invariants."""

    def test_calendar_utc_vs_stockholm_synthetic_boundary(self):
        """Confirm UTC vs Europe/Stockholm catches local hour shifts and midnight boundary crossings."""
        # 2024-06-05 22:00 UTC == 2024-06-06 00:00 CEST (Swedish National Day, public holiday)
        idx = pd.DatetimeIndex(
            [
                pd.Timestamp("2024-06-05 22:00:00+00:00"),
                pd.Timestamp("2024-06-06 10:00:00+00:00"),
            ]
        )
        res = inspect_calendar_utc_vs_local(idx)
        self.assertEqual(res["n_timestamps"], 2)
        self.assertEqual(res["columns"]["hour_of_day"]["mismatch_count"], 2)
        self.assertEqual(res["columns"]["day_of_week"]["mismatch_count"], 1)
        self.assertEqual(res["columns"]["is_public_holiday"]["mismatch_count"], 1)

    def test_fresh_clone_handles_absent_raw_xml_gracefully(self):
        """Ensure missing raw XMLs and missing [6.1.A] Parquet report explicit partial diagnostics."""
        act_path = PROCESSED_DATA_DIR / DEFAULT_ACTUAL_FILENAME
        fc_path = PROCESSED_DATA_DIR / DEFAULT_FORECAST_FILENAME
        if not fc_path.exists():
            self.skipTest("Tracked [6.1.B] forecast Parquet not present.")

        # 1. Missing raw XMLs only
        if act_path.exists():
            with tempfile.TemporaryDirectory() as empty_raw:
                summary = run_verification(
                    actual_parquet_path=act_path,
                    forecast_parquet_path=fc_path,
                    raw_dir=Path(empty_raw),
                )
                recs = summary["cryptographic_provenance"]["manifests_and_raw_xml"]
                self.assertEqual(len(recs), 8)
                self.assertTrue(all(not r["local_raw_present"] for r in recs))
                self.assertIn("local XML absent (gitignored)", format_text_report(summary))

        # 2. Missing [6.1.A] Parquet (fresh clone): must report partial status and exit 2
        with tempfile.TemporaryDirectory() as empty_dir:
            missing_act = Path(empty_dir) / "missing_actual.parquet"
            partial = run_verification(
                actual_parquet_path=missing_act,
                forecast_parquet_path=fc_path,
                raw_dir=Path(empty_dir),
            )
            self.assertEqual(partial["status"], "PARTIAL_MISSING_ACTUAL_LOAD")
            self.assertGreater(len(partial["unavailable_checks"]), 0)
            self.assertGreater(len(partial["acquisition_instructions"]), 0)
            self.assertIsNotNone(partial["acquired_records"]["day_ahead_forecast_6_1_b"])
            rc = main(["--json", "--actual-parquet", str(missing_act)])
            self.assertEqual(rc, 2)

    def test_tracked_parquet_continuity_measurements_and_alignment(self):
        """Verify dynamic audit counts match the frozen Parquet record without model training."""
        act_path = PROCESSED_DATA_DIR / DEFAULT_ACTUAL_FILENAME
        fc_path = PROCESSED_DATA_DIR / DEFAULT_FORECAST_FILENAME
        if not (act_path.exists() and fc_path.exists()):
            self.skipTest("Tracked processed Parquet files not present.")

        summary = run_verification(actual_parquet_path=act_path, forecast_parquet_path=fc_path)

        core = summary["modelling_core_2022_2024"]
        self.assertEqual(core["expected_hourly_timestamps"], 26304)
        self.assertEqual(core["actual_load_6_1_a"]["observed_timestamps"], 26261)
        self.assertEqual(core["actual_load_6_1_a"]["missing_timestamps"], 43)
        self.assertEqual(core["actual_load_6_1_a"]["duplicate_timestamps"], 0)
        self.assertEqual(core["day_ahead_forecast_6_1_b"]["observed_timestamps"], 26237)
        self.assertEqual(core["day_ahead_forecast_6_1_b"]["missing_timestamps"], 67)
        self.assertEqual(core["cross_series_missing_overlap"]["simultaneous_dual_missing"], 0)

        # Measurement integrity checks
        act_m = summary["acquired_records"]["actual_load_6_1_a"]["measurements_full_2022_2025"]
        self.assertEqual(act_m["missing_measurement_values"], 0)
        self.assertEqual(act_m["non_positive_count"], 0)
        self.assertEqual(act_m["units"], ["MAW"])

        # 2025 PT15M structural transition
        tr25 = summary["acquired_records"]["actual_load_6_1_a"]["transition_2025"]
        self.assertEqual(tr25["transition_timestamp_utc"], "2025-12-01 23:00:00+00:00")
        self.assertEqual(tr25["pt60m_rows"], 8029)
        self.assertEqual(tr25["pt15m_rows"], 2864)

        # Calendar UTC vs Europe/Stockholm canonical grid diagnostic
        cal_cols = summary["calendar_utc_vs_europe_stockholm"]["canonical_2022_2024_grid"]["columns"]
        self.assertEqual(cal_cols["hour_of_day"]["mismatch_count"], 26304)
        self.assertEqual(cal_cols["day_of_week"]["mismatch_count"], 1740)
        self.assertEqual(cal_cols["is_public_holiday"]["mismatch_count"], 101)

        # Training-free operational comparison subset alignment (N=4,376 vs N=4,385)
        h2op = summary["training_free_benchmark_reproduction"]["h2_test_h24_operational_alignment"]
        self.assertEqual(h2op["full_h24_test_n"], 4385)
        self.assertEqual(h2op["aligned_h24_test_n"], 4376)
        self.assertAlmostEqual(h2op["entsoe_6_1_b_aligned"]["mae_mw"], 230.79, places=2)
        self.assertAlmostEqual(h2op["daily_snaive_aligned"]["mae_mw"], 488.16, places=2)

    def test_manifests_lf_size_consistency_when_raw_present(self):
        """Verify manifest file_size_bytes matches LF-normalized XML length whenever local XMLs exist."""
        recs = inspect_manifests_and_raw_xml(METADATA_DIR, RAW_DATA_DIR)
        self.assertEqual(len(recs), 8)
        for rec in recs:
            if rec["local_raw_present"]:
                self.assertTrue(rec["lf_size_matches_manifest"])

    def test_cli_json_exit_code_zero(self):
        """Smoke-test CLI --json output matches COMPLETE (rc=0) or PARTIAL (rc=2) dataset state."""
        import contextlib
        import io

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["--json"])
        parsed = json.loads(buf.getvalue())
        self.assertIn("modelling_core_2022_2024", parsed)
        if (PROCESSED_DATA_DIR / DEFAULT_ACTUAL_FILENAME).exists():
            self.assertEqual(rc, 0)
            self.assertEqual(parsed["status"], "COMPLETE")
        else:
            self.assertEqual(rc, 2)
            self.assertEqual(parsed["status"], "PARTIAL_MISSING_ACTUAL_LOAD")


if __name__ == "__main__":
    unittest.main()
