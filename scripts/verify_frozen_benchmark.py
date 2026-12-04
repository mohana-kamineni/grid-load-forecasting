"""Retrospective, training-free offline verification for the frozen SE3 benchmark.

Dynamically inspects the preserved processed Parquet datasets (and local raw XML
archives if present on disk) to verify:
1. Cryptographic SHA-256 provenance of tracked Parquet files and local XML manifests.
2. Total acquired records by year, series, and temporal resolution (PT60M vs PT15M).
3. Canonical 2022-2024 hourly continuity, partition missingness, and cross-series overlap.
4. Measurement integrity among observed records (NaNs, non-positive values, ranges).
5. UTC versus Europe/Stockholm calendar feature differences across canonical and eligible
   modeling timestamps.
6. Directly reproducible training-free baseline and ENTSO-E [6.1.B] operational alignment
   calculations (distinct from GBDT results that require deterministic model fitting).

Does NOT retrain models, modify frozen datasets, or overwrite historical reports.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from config.settings import DATA_DIR, METADATA_DIR, PROCESSED_DATA_DIR, RAW_DATA_DIR  # noqa: E402
from src.baselines.models import (  # noqa: E402
    DailySeasonalNaiveBaseline,
    PersistenceBaseline,
    WeeklySeasonalNaiveBaseline,
    compute_metrics,
    evaluate_baseline,
)
from src.features.calendar import compute_target_calendar_features  # noqa: E402

CORE_START_UTC = pd.Timestamp("2022-01-01 00:00:00+00:00")
CORE_END_UTC = pd.Timestamp("2024-12-31 23:00:00+00:00")

PARTITION_WINDOWS = {
    "train": (
        pd.Timestamp("2022-01-01 00:00:00+00:00"),
        pd.Timestamp("2023-12-31 23:00:00+00:00"),
    ),
    "validation": (
        pd.Timestamp("2024-01-01 00:00:00+00:00"),
        pd.Timestamp("2024-06-30 23:00:00+00:00"),
    ),
    "test": (
        pd.Timestamp("2024-07-01 00:00:00+00:00"),
        pd.Timestamp("2024-12-31 23:00:00+00:00"),
    ),
}

DEFAULT_ACTUAL_FILENAME = "real_se3_actual_load_6_1_a_2022_2025.parquet"
DEFAULT_FORECAST_FILENAME = "real_se3_day_ahead_forecast_6_1_b_2022_2025.parquet"


def sha256_file(path: Path) -> str:
    """Compute hex SHA-256 digest for an existing file without loading all at once."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_calendar_utc_vs_local(
    timestamps_utc: pd.DatetimeIndex,
    local_tz: str = "Europe/Stockholm",
) -> Dict[str, Any]:
    """Compare UTC vs local calendar attributes computed on target timestamps."""
    if len(timestamps_utc) == 0:
        return {"n_timestamps": 0, "columns": {}}

    cal_utc = compute_target_calendar_features(timestamps_utc)
    local_idx = timestamps_utc.tz_convert(local_tz)
    # compute_target_calendar_features extracts .hour, .dayofweek, .date() directly from the passed index.
    cal_local = compute_target_calendar_features(local_idx)

    n = len(timestamps_utc)
    columns: Dict[str, Dict[str, Any]] = {}
    for col in cal_utc.columns:
        mismatch_count = int((cal_utc[col].values != cal_local[col].values).sum())
        columns[col] = {
            "mismatch_count": mismatch_count,
            "mismatch_pct": round(mismatch_count / n * 100.0, 2),
        }
    return {"n_timestamps": n, "local_tz": local_tz, "columns": columns}


def _summarize_series_year_resolutions(df: pd.DataFrame) -> Dict[int, Dict[str, Any]]:
    """Summarize observation counts and resolution breakdown by UTC calendar year."""
    out: Dict[int, Dict[str, Any]] = {}
    for yr in sorted(df.index.year.unique()):
        sub = df[df.index.year == yr]
        res_counts = (
            {str(k): int(v) for k, v in sub["resolution"].value_counts().items()}
            if "resolution" in sub.columns
            else {}
        )
        out[int(yr)] = {"rows": int(len(sub)), "resolutions": res_counts}
    return out


def _summarize_2025_transition(df: pd.DataFrame) -> Dict[str, Any]:
    """Inspect the December 2025 PT60M -> PT15M structural transition."""
    sub_2025 = df[df.index.year == 2025]
    if sub_2025.empty or "resolution" not in sub_2025.columns:
        return {"present": False}

    p60 = sub_2025[sub_2025["resolution"] == "PT60M"]
    p15 = sub_2025[sub_2025["resolution"] == "PT15M"]
    if p60.empty or p15.empty:
        return {
            "present": True,
            "pt60m_rows": int(len(p60)),
            "pt15m_rows": int(len(p15)),
            "transition_timestamp_utc": None,
        }

    pt15_start = p15.index.min()
    expected_p60 = pd.date_range("2025-01-01 00:00:00+00:00", pt15_start - pd.Timedelta(hours=1), freq="1h", tz="UTC")
    expected_p15 = pd.date_range(pt15_start, "2025-12-31 23:45:00+00:00", freq="15min", tz="UTC")
    missing_p60 = int(len(expected_p60.difference(p60.index)))
    missing_p15 = int(len(expected_p15.difference(p15.index)))

    return {
        "present": True,
        "pt60m_rows": int(len(p60)),
        "pt60m_start_utc": str(p60.index.min()),
        "pt60m_end_utc": str(p60.index.max()),
        "pt60m_expected": int(len(expected_p60)),
        "pt60m_missing": missing_p60,
        "transition_timestamp_utc": str(pt15_start),
        "pt15m_rows": int(len(p15)),
        "pt15m_end_utc": str(p15.index.max()),
        "pt15m_expected": int(len(expected_p15)),
        "pt15m_missing_quarter_hours": missing_p15,
        "equivalent_physical_missing_hours": round(missing_p60 + missing_p15 / 4.0, 2),
    }


def _summarize_measurements(df: pd.DataFrame) -> Dict[str, Any]:
    """Summarize measurement values, missing values, units, and range bounds."""
    vals = df["load_mw"].astype(float)
    valid = vals.dropna()
    units = sorted(df["unit"].astype(str).unique().tolist()) if "unit" in df.columns else []
    areas = sorted(df["area_code"].astype(str).unique().tolist()) if "area_code" in df.columns else []
    return {
        "observed_records": int(len(df)),
        "missing_measurement_values": int(vals.isna().sum()),
        "non_positive_count": int((valid <= 0).sum()),
        "min_mw": round(float(valid.min()), 2) if len(valid) else None,
        "p01_mw": round(float(valid.quantile(0.01)), 2) if len(valid) else None,
        "median_mw": round(float(valid.median()), 2) if len(valid) else None,
        "p99_mw": round(float(valid.quantile(0.99)), 2) if len(valid) else None,
        "max_mw": round(float(valid.max()), 2) if len(valid) else None,
        "units": units,
        "area_codes": areas,
    }


def inspect_manifests_and_raw_xml(
    metadata_dir: Path,
    raw_dir: Path,
) -> List[Dict[str, Any]]:
    """Verify query manifests against locally archived raw XML files when present."""
    records: List[Dict[str, Any]] = []
    if not metadata_dir.exists():
        return records

    for mf in sorted(metadata_dir.glob("*_manifest.json")):
        meta = json.loads(mf.read_text(encoding="utf-8"))
        raw_filename = meta.get("raw_filename")
        raw_path = raw_dir / raw_filename if raw_filename else None
        raw_exists = bool(raw_path and raw_path.exists())

        rev_num: Optional[str] = None
        doc_created: Optional[str] = None
        disk_bytes: Optional[int] = None
        lf_bytes: Optional[int] = None
        raw_sha256: Optional[str] = None

        if raw_exists and raw_path is not None:
            raw_bytes = raw_path.read_bytes()
            disk_bytes = len(raw_bytes)
            lf_bytes = len(raw_bytes.replace(b"\r\n", b"\n"))
            raw_sha256 = hashlib.sha256(raw_bytes).hexdigest()
            try:
                root = ET.fromstring(raw_bytes)
                ns_uri = root.tag.split("}")[0].strip("{") if "}" in root.tag else ""
                ns = {"ns": ns_uri} if ns_uri else {}
                rev_el = root.find("ns:revisionNumber", ns) if ns else root.find("revisionNumber")
                cre_el = root.find("ns:createdDateTime", ns) if ns else root.find("createdDateTime")
                rev_num = rev_el.text if rev_el is not None else None
                doc_created = cre_el.text if cre_el is not None else None
            except ET.ParseError:
                rev_num = "PARSE_ERROR"

        records.append(
            {
                "manifest_file": mf.name,
                "series_label": meta.get("series_label"),
                "year": meta.get("year"),
                "document_type": meta.get("document_type"),
                "process_type": meta.get("process_type"),
                "bidding_zone": meta.get("bidding_zone"),
                "retrieved_at_utc": meta.get("retrieved_at_utc"),
                "raw_filename": raw_filename,
                "manifest_file_size_bytes": meta.get("file_size_bytes"),
                "local_raw_present": raw_exists,
                "local_disk_bytes": disk_bytes,
                "local_lf_normalized_bytes": lf_bytes,
                "lf_size_matches_manifest": (lf_bytes == meta.get("file_size_bytes")) if raw_exists else None,
                "xml_revision_number": rev_num,
                "xml_created_datetime": doc_created,
                "retrospective_sha256": raw_sha256,
            }
        )
    return records


def run_verification(
    actual_parquet_path: Optional[Path] = None,
    forecast_parquet_path: Optional[Path] = None,
    metadata_dir: Optional[Path] = None,
    raw_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run full retrospective, training-free verification on preserved repository data."""
    act_path = Path(actual_parquet_path or (PROCESSED_DATA_DIR / DEFAULT_ACTUAL_FILENAME))
    fc_path = Path(forecast_parquet_path or (PROCESSED_DATA_DIR / DEFAULT_FORECAST_FILENAME))
    meta_dir = Path(metadata_dir or METADATA_DIR)
    raw_xml_dir = Path(raw_dir or RAW_DATA_DIR)

    ideal_core_idx = pd.date_range(CORE_START_UTC, CORE_END_UTC, freq="1h", tz="UTC")
    cal_canonical = inspect_calendar_utc_vs_local(ideal_core_idx)

    if not act_path.exists():
        parquet_hashes: Dict[str, Any] = {
            act_path.name: {"present": False, "path": str(act_path)},
        }
        fc_acquired: Optional[Dict[str, Any]] = None
        fc_core_info: Optional[Dict[str, Any]] = None
        if fc_path.exists():
            df_fc = pd.read_parquet(fc_path)
            fc_core = df_fc[(df_fc.index >= CORE_START_UTC) & (df_fc.index <= CORE_END_UTC)]
            miss_fc = ideal_core_idx.difference(fc_core.index)
            parquet_hashes[fc_path.name] = {
                "present": True,
                "bytes": int(fc_path.stat().st_size),
                "sha256": sha256_file(fc_path),
            }
            fc_acquired = {
                "total_rows": int(len(df_fc)),
                "start_utc": str(df_fc.index.min()),
                "end_utc": str(df_fc.index.max()),
                "by_year": _summarize_series_year_resolutions(df_fc),
                "transition_2025": _summarize_2025_transition(df_fc),
                "measurements_full_2022_2025": _summarize_measurements(df_fc),
            }
            fc_core_info = {
                "observed_timestamps": int(len(fc_core)),
                "missing_timestamps": int(len(miss_fc)),
                "missing_pct": round(len(miss_fc) / len(ideal_core_idx) * 100.0, 4),
                "duplicate_timestamps": int(fc_core.index.duplicated().sum()),
                "is_monotonic_increasing": bool(fc_core.index.is_monotonic_increasing),
                "measurements": _summarize_measurements(fc_core),
            }
        return {
            "status": "PARTIAL_MISSING_ACTUAL_LOAD",
            "verification_scope": "Partial offline check on fresh clone (Actual Total Load [6.1.A] Parquet absent)",
            "missing_required_files": [str(act_path)],
            "unavailable_checks": [
                "Actual Total Load [6.1.A] annual counts, continuity (26,261/26,304), and measurement checks",
                "Cross-series [6.1.A] vs [6.1.B] missing-timestamp overlap audit",
                "Partition-level [6.1.A] missingness accounting",
                "Observed-row calendar UTC vs Europe/Stockholm discrepancy checks",
                "Training-free Phase 1 baseline and ENTSO-E [6.1.B] aligned operational comparison",
            ],
            "acquisition_instructions": [
                "1. Follow docs/entsoe_access_guide.md to obtain an ENTSO-E REST API token (or export manual CSVs).",
                "2. Configure ENTSOE_API_KEY in a local .env file and run: python -m src.data.acquire",
                "3. Note: [6.1.A] is excluded from Git under ENTSO-E Terms of Use Clause 3.1; newly fetched data may reflect upstream settlement revisions relative to the 2026-09-24 frozen snapshot.",
            ],
            "fresh_clone_note": (
                "Full benchmark verification cannot pass until real_se3_actual_load_6_1_a_2022_2025.parquet is acquired locally."
            ),
            "cryptographic_provenance": {
                "processed_parquet": parquet_hashes,
                "manifests_and_raw_xml": inspect_manifests_and_raw_xml(meta_dir, raw_xml_dir),
            },
            "acquired_records": {
                "actual_load_6_1_a": None,
                "day_ahead_forecast_6_1_b": fc_acquired,
            },
            "modelling_core_2022_2024": {
                "expected_hourly_timestamps": int(len(ideal_core_idx)),
                "actual_load_6_1_a": None,
                "day_ahead_forecast_6_1_b": fc_core_info,
                "cross_series_missing_overlap": None,
                "partitions": None,
            },
            "calendar_utc_vs_europe_stockholm": {
                "canonical_2022_2024_grid": cal_canonical,
                "observed_2022_2024_actual_rows": None,
                "eligible_2024_h2_test_h24_targets": None,
            },
            "training_free_benchmark_reproduction": None,
        }

    df_act = pd.read_parquet(act_path)
    df_fc = pd.read_parquet(fc_path)

    act_core = df_act[(df_act.index >= CORE_START_UTC) & (df_act.index <= CORE_END_UTC)]
    fc_core = df_fc[(df_fc.index >= CORE_START_UTC) & (df_fc.index <= CORE_END_UTC)]

    miss_act = ideal_core_idx.difference(act_core.index)
    miss_fc = ideal_core_idx.difference(fc_core.index)
    dual_missing = miss_act.intersection(miss_fc)

    # Partition missingness
    partition_stats: Dict[str, Dict[str, Any]] = {}
    for pname, (p_start, p_end) in PARTITION_WINDOWS.items():
        p_idx = ideal_core_idx[(ideal_core_idx >= p_start) & (ideal_core_idx <= p_end)]
        p_act_obs = act_core.index[(act_core.index >= p_start) & (act_core.index <= p_end)]
        p_fc_obs = fc_core.index[(fc_core.index >= p_start) & (fc_core.index <= p_end)]
        p_miss_act = p_idx.difference(p_act_obs)
        p_miss_fc = p_idx.difference(p_fc_obs)
        partition_stats[pname] = {
            "expected_hours": int(len(p_idx)),
            "actual_load_observed": int(len(p_act_obs)),
            "actual_load_missing": int(len(p_miss_act)),
            "actual_load_missing_pct": round(len(p_miss_act) / len(p_idx) * 100.0, 4),
            "forecast_observed": int(len(p_fc_obs)),
            "forecast_missing": int(len(p_miss_fc)),
            "forecast_missing_pct": round(len(p_miss_fc) / len(p_idx) * 100.0, 4),
        }

    # Calendar diagnostics: canonical 26,304 grid vs eligible observed rows & test h=24 target set
    cal_observed_core = inspect_calendar_utc_vs_local(act_core.index)

    test_h24_targets_eligible = act_core.index[
        (act_core.index >= pd.Timestamp("2024-07-02 00:00:00+00:00"))
        & (act_core.index <= pd.Timestamp("2024-12-31 23:00:00+00:00"))
    ]
    cal_test_h24 = inspect_calendar_utc_vs_local(test_h24_targets_eligible)

    # Training-free reproducible baseline & ENTSO-E [6.1.B] comparisons
    s_raw = act_core["load_mw"].reindex(ideal_core_idx)
    s_causal = s_raw.ffill()
    s_fc = fc_core["load_mw"].reindex(ideal_core_idx)

    phase1_baselines: Dict[str, Dict[str, Any]] = {}
    for horizon, model in [
        (1, PersistenceBaseline()),
        (6, DailySeasonalNaiveBaseline("causal_origin")),
        (24, DailySeasonalNaiveBaseline("causal_origin")),
        (168, WeeklySeasonalNaiveBaseline()),
    ]:
        metrics, _, _ = evaluate_baseline(s_raw, model, horizon=horizon, warmup_hours=168)
        phase1_baselines[f"h{horizon}_{metrics.model_name}"] = {
            "n_observations": int(metrics.n_observations),
            "mae_mw": metrics.mae_mw,
            "rmse_mw": metrics.rmse_mw,
            "mape_percent": metrics.mape_percent,
            "mean_bias_mw": metrics.mean_bias_mw,
        }

    # Operational H2 test window alignment check (N=4,385 vs N=4,376, training-free parts)
    test_start, test_end = PARTITION_WINDOWS["test"]
    origins_h24 = ideal_core_idx[
        (ideal_core_idx >= test_start) & (ideal_core_idx <= test_end - pd.Timedelta(hours=24))
    ]
    targets_h24_potential = origins_h24 + pd.Timedelta(hours=24)
    valid_actual_mask = ~s_raw.loc[targets_h24_potential].isna()
    targets_h24_actual = targets_h24_potential[valid_actual_mask.values]  # N=4,385
    y_test_full = s_raw.loc[targets_h24_actual]
    dsn_pred_full = DailySeasonalNaiveBaseline("causal_origin").predict(s_causal, horizon=24).loc[targets_h24_actual]
    dsn_full_m = compute_metrics(y_test_full.values, dsn_pred_full.values, "Daily_SNaive_full", 24)

    fc_on_test = s_fc.loc[targets_h24_actual]
    aligned_mask = ~fc_on_test.isna()  # N=4,376
    y_test_aligned = y_test_full[aligned_mask]
    fc_aligned = fc_on_test[aligned_mask]
    dsn_aligned = dsn_pred_full[aligned_mask]
    entsoe_m = compute_metrics(y_test_aligned.values, fc_aligned.values, "ENTSO-E_6_1_B", 24)
    entsoe_r = round(float(np.corrcoef(y_test_aligned.values, fc_aligned.values)[0, 1]), 4)
    dsn_aligned_m = compute_metrics(y_test_aligned.values, dsn_aligned.values, "Daily_SNaive_aligned", 24)

    # Full-core ENTSO-E comparison (Gate 0.5 vs Phase 1 post-warmup)
    both_full = (~s_raw.isna()) & (~s_fc.isna())
    ent_full_m = compute_metrics(s_raw[both_full].values, s_fc[both_full].values, "ENTSO-E_2022_2024", 24)
    ent_full_r = round(float(np.corrcoef(s_raw[both_full].values, s_fc[both_full].values)[0, 1]), 4)

    s_raw_pw = s_raw.iloc[168:]
    s_fc_pw = s_fc.iloc[168:]
    both_pw = (~s_raw_pw.isna()) & (~s_fc_pw.isna())
    ent_pw_m = compute_metrics(s_raw_pw[both_pw].values, s_fc_pw[both_pw].values, "ENTSO-E_post_warmup", 24)
    ent_pw_r = round(float(np.corrcoef(s_raw_pw[both_pw].values, s_fc_pw[both_pw].values)[0, 1]), 4)

    parquet_hashes = {
        act_path.name: {"present": True, "bytes": int(act_path.stat().st_size), "sha256": sha256_file(act_path)},
        fc_path.name: {"present": True, "bytes": int(fc_path.stat().st_size), "sha256": sha256_file(fc_path)},
    }

    return {
        "status": "COMPLETE",
        "verification_scope": "Retrospective, training-free offline verification from preserved Parquet datasets",
        "fresh_clone_note": (
            "All Parquet continuity, calendar, baseline, and ENTSO-E [6.1.B] checks execute directly from "
            "data/processed/*.parquet without model retraining once local [6.1.A] is present. GBDT metrics "
            "(e.g., h=24 N=4,376 retrospective subset check) require running src/models/gbdt.py; raw XML "
            "verification requires gitignored local archives in data/raw/."
        ),
        "cryptographic_provenance": {
            "processed_parquet": parquet_hashes,
            "manifests_and_raw_xml": inspect_manifests_and_raw_xml(meta_dir, raw_xml_dir),
        },
        "acquired_records": {
            "actual_load_6_1_a": {
                "total_rows": int(len(df_act)),
                "start_utc": str(df_act.index.min()),
                "end_utc": str(df_act.index.max()),
                "by_year": _summarize_series_year_resolutions(df_act),
                "transition_2025": _summarize_2025_transition(df_act),
                "measurements_full_2022_2025": _summarize_measurements(df_act),
            },
            "day_ahead_forecast_6_1_b": {
                "total_rows": int(len(df_fc)),
                "start_utc": str(df_fc.index.min()),
                "end_utc": str(df_fc.index.max()),
                "by_year": _summarize_series_year_resolutions(df_fc),
                "transition_2025": _summarize_2025_transition(df_fc),
                "measurements_full_2022_2025": _summarize_measurements(df_fc),
            },
        },
        "modelling_core_2022_2024": {
            "expected_hourly_timestamps": int(len(ideal_core_idx)),
            "actual_load_6_1_a": {
                "observed_timestamps": int(len(act_core)),
                "missing_timestamps": int(len(miss_act)),
                "missing_pct": round(len(miss_act) / len(ideal_core_idx) * 100.0, 4),
                "duplicate_timestamps": int(act_core.index.duplicated().sum()),
                "is_monotonic_increasing": bool(act_core.index.is_monotonic_increasing),
                "measurements": _summarize_measurements(act_core),
            },
            "day_ahead_forecast_6_1_b": {
                "observed_timestamps": int(len(fc_core)),
                "missing_timestamps": int(len(miss_fc)),
                "missing_pct": round(len(miss_fc) / len(ideal_core_idx) * 100.0, 4),
                "duplicate_timestamps": int(fc_core.index.duplicated().sum()),
                "is_monotonic_increasing": bool(fc_core.index.is_monotonic_increasing),
                "measurements": _summarize_measurements(fc_core),
            },
            "cross_series_missing_overlap": {
                "actual_missing_present_in_forecast": int(len(miss_act.intersection(fc_core.index))),
                "forecast_missing_present_in_actual": int(len(miss_fc.intersection(act_core.index))),
                "simultaneous_dual_missing": int(len(dual_missing)),
            },
            "partitions": partition_stats,
        },
        "calendar_utc_vs_europe_stockholm": {
            "canonical_2022_2024_grid": cal_canonical,
            "observed_2022_2024_actual_rows": cal_observed_core,
            "eligible_2024_h2_test_h24_targets": cal_test_h24,
        },
        "training_free_benchmark_reproduction": {
            "phase1_best_heuristic_baselines_2022_2024_post_warmup": phase1_baselines,
            "entsoe_2022_2024_all_common": {
                "n_aligned": int(both_full.sum()),
                "mae_mw": ent_full_m.mae_mw,
                "rmse_mw": ent_full_m.rmse_mw,
                "mape_percent": ent_full_m.mape_percent,
                "mean_bias_mw": ent_full_m.mean_bias_mw,
                "pearson_r": ent_full_r,
            },
            "entsoe_2022_2024_post_warmup": {
                "n_aligned": int(both_pw.sum()),
                "mae_mw": ent_pw_m.mae_mw,
                "rmse_mw": ent_pw_m.rmse_mw,
                "mape_percent": ent_pw_m.mape_percent,
                "mean_bias_mw": ent_pw_m.mean_bias_mw,
                "pearson_r": ent_pw_r,
            },
            "h2_test_h24_operational_alignment": {
                "full_h24_test_n": int(len(y_test_full)),
                "daily_snaive_full_test": {
                    "mae_mw": dsn_full_m.mae_mw,
                    "rmse_mw": dsn_full_m.rmse_mw,
                    "mape_percent": dsn_full_m.mape_percent,
                    "mean_bias_mw": dsn_full_m.mean_bias_mw,
                },
                "aligned_h24_test_n": int(aligned_mask.sum()),
                "entsoe_6_1_b_aligned": {
                    "mae_mw": entsoe_m.mae_mw,
                    "rmse_mw": entsoe_m.rmse_mw,
                    "mape_percent": entsoe_m.mape_percent,
                    "mean_bias_mw": entsoe_m.mean_bias_mw,
                    "pearson_r": entsoe_r,
                },
                "daily_snaive_aligned": {
                    "mae_mw": dsn_aligned_m.mae_mw,
                    "rmse_mw": dsn_aligned_m.rmse_mw,
                    "mape_percent": dsn_aligned_m.mape_percent,
                    "mean_bias_mw": dsn_aligned_m.mean_bias_mw,
                },
            },
        },
    }


def format_text_report(summary: Dict[str, Any]) -> str:
    """Format verification results as a concise human-readable report."""
    lines: List[str] = [
        "=== FROZEN SE3 BENCHMARK: OFFLINE DATA-QUALITY & PROVENANCE VERIFICATION ===",
        f"Status: {summary.get('status', 'COMPLETE')}",
        f"Scope: {summary['verification_scope']}",
        "",
        "[1] Processed Parquet SHA-256 Checksums:",
    ]
    for fname, info in summary["cryptographic_provenance"]["processed_parquet"].items():
        if info.get("present", True):
            lines.append(f"  - {fname}: {info['bytes']:,} bytes | sha256={info['sha256']}")
        else:
            lines.append(f"  - {fname}: MISSING LOCALLY ({info.get('path')})")

    raw_recs = summary["cryptographic_provenance"]["manifests_and_raw_xml"]
    present_cnt = sum(1 for r in raw_recs if r["local_raw_present"])
    lines.append(f"  - Query manifests inspected: {len(raw_recs)} ({present_cnt} local raw XMLs present)")
    for r in raw_recs:
        status = (
            f"rev={r['xml_revision_number']}, disk={r['local_disk_bytes']:,}B, "
            f"LF={r['local_lf_normalized_bytes']:,}B (manifest={r['manifest_file_size_bytes']:,}B), "
            f"sha256={r['retrospective_sha256'][:16]}..."
            if r["local_raw_present"]
            else "local XML absent (gitignored)"
        )
        lines.append(f"    * {r['manifest_file']}: {status}")

    lines.append("")
    lines.append("[2] Acquired Records by Series & Year (2022-2025):")
    for label, sinfo in summary["acquired_records"].items():
        if sinfo is None:
            lines.append(f"  - {label}: UNAVAILABLE (missing local Parquet)")
            continue
        m = sinfo["measurements_full_2022_2025"]
        lines.append(
            f"  - {label}: {sinfo['total_rows']:,} rows ({sinfo['start_utc']} -> {sinfo['end_utc']}), "
            f"units={m['units']}, area={m['area_codes']}, NaNs={m['missing_measurement_values']}, "
            f"<=0={m['non_positive_count']}, range=[{m['min_mw']}, {m['max_mw']}] MW"
        )
        for yr, yinfo in sinfo["by_year"].items():
            lines.append(f"    * {yr}: {yinfo['rows']:,} rows {yinfo['resolutions']}")
        tr = sinfo["transition_2025"]
        if tr.get("present") and tr.get("transition_timestamp_utc"):
            lines.append(
                f"    * 2025 PT15M cutover: {tr['transition_timestamp_utc']} "
                f"(PT60M missing={tr['pt60m_missing']}, PT15M missing={tr['pt15m_missing_quarter_hours']}, "
                f"equiv_missing_hours={tr['equivalent_physical_missing_hours']})"
            )

    core = summary["modelling_core_2022_2024"]
    a = core["actual_load_6_1_a"]
    f = core["day_ahead_forecast_6_1_b"]
    ov = core["cross_series_missing_overlap"]
    lines.append("")
    lines.append(f"[3] 2022-2024 Modelling Core (Expected = {core['expected_hourly_timestamps']:,} physical UTC hours):")
    if a is None:
        lines.append("  - Actual [6.1.A]: UNAVAILABLE (missing local Parquet)")
    else:
        lines.append(
            f"  - Actual [6.1.A]: observed={a['observed_timestamps']:,}, missing={a['missing_timestamps']} "
            f"({a['missing_pct']:.4f}%), dups={a['duplicate_timestamps']}, NaNs={a['measurements']['missing_measurement_values']}, "
            f"<=0={a['measurements']['non_positive_count']}"
        )
    if f is None:
        lines.append("  - Forecast [6.1.B]: UNAVAILABLE")
    else:
        lines.append(
            f"  - Forecast [6.1.B]: observed={f['observed_timestamps']:,}, missing={f['missing_timestamps']} "
            f"({f['missing_pct']:.4f}%), dups={f['duplicate_timestamps']}, NaNs={f['measurements']['missing_measurement_values']}, "
            f"<=0={f['measurements']['non_positive_count']}"
        )
    if ov is not None:
        lines.append(
            f"  - Missing overlap: actual_missing_in_fc={ov['actual_missing_present_in_forecast']}/{a['missing_timestamps']}, "
            f"fc_missing_in_actual={ov['forecast_missing_present_in_actual']}/{f['missing_timestamps']}, dual_missing={ov['simultaneous_dual_missing']}"
        )
    if core["partitions"]:
        for pname, pinfo in core["partitions"].items():
            lines.append(
                f"    * {pname}: exp={pinfo['expected_hours']:,}h | 6.1.A obs={pinfo['actual_load_observed']:,} miss={pinfo['actual_load_missing']} ({pinfo['actual_load_missing_pct']:.4f}%) | 6.1.B obs={pinfo['forecast_observed']:,} miss={pinfo['forecast_missing']} ({pinfo['forecast_missing_pct']:.4f}%)"
            )

    cal = summary["calendar_utc_vs_europe_stockholm"]
    lines.append("")
    lines.append("[4] UTC vs Europe/Stockholm Calendar Diagnostic:")
    for scope_name, cinfo in [
        ("Canonical 2022-2024 grid", cal["canonical_2022_2024_grid"]),
        ("Observed 2022-2024 actual rows", cal["observed_2022_2024_actual_rows"]),
        ("Eligible 2024 H2 test h=24 targets", cal["eligible_2024_h2_test_h24_targets"]),
    ]:
        if cinfo is None:
            lines.append(f"  - {scope_name}: UNAVAILABLE (missing local [6.1.A])")
            continue
        cols = cinfo["columns"]
        lines.append(
            f"  - {scope_name} (N={cinfo['n_timestamps']:,}): "
            f"hour_of_day={cols['hour_of_day']['mismatch_count']:,} ({cols['hour_of_day']['mismatch_pct']:.1f}%), "
            f"day_of_week={cols['day_of_week']['mismatch_count']:,} ({cols['day_of_week']['mismatch_pct']:.2f}%), "
            f"is_public_holiday={cols['is_public_holiday']['mismatch_count']:,} ({cols['is_public_holiday']['mismatch_pct']:.2f}%)"
        )

    bench = summary["training_free_benchmark_reproduction"]
    if bench is None:
        lines.extend(
            [
                "",
                "[5] Unavailable Checks & Required Acquisition Steps:",
                *[f"  - Unavailable: {u}" for u in summary.get("unavailable_checks", [])],
                *[f"  - Action: {step}" for step in summary.get("acquisition_instructions", [])],
            ]
        )
    else:
        h2op = bench["h2_test_h24_operational_alignment"]
        lines.extend(
            [
                "",
                "[5] Directly Reproducible Training-Free Comparisons:",
                f"  - 2022-2024 ENTSO-E [6.1.B] all common (N={bench['entsoe_2022_2024_all_common']['n_aligned']:,}): MAE={bench['entsoe_2022_2024_all_common']['mae_mw']:.2f} MW (r={bench['entsoe_2022_2024_all_common']['pearson_r']:.4f})",
                f"  - 2022-2024 ENTSO-E [6.1.B] post-warmup (N={bench['entsoe_2022_2024_post_warmup']['n_aligned']:,}): MAE={bench['entsoe_2022_2024_post_warmup']['mae_mw']:.2f} MW (r={bench['entsoe_2022_2024_post_warmup']['pearson_r']:.4f})",
                f"  - H2 Test h=24 Daily S-Naive full (N={h2op['full_h24_test_n']:,}): MAE={h2op['daily_snaive_full_test']['mae_mw']:.2f} MW, RMSE={h2op['daily_snaive_full_test']['rmse_mw']:.2f}, Bias={h2op['daily_snaive_full_test']['mean_bias_mw']:+.2f}",
                f"  - H2 Test h=24 Aligned Subset (N={h2op['aligned_h24_test_n']:,}): ENTSO-E MAE={h2op['entsoe_6_1_b_aligned']['mae_mw']:.2f} MW (r={h2op['entsoe_6_1_b_aligned']['pearson_r']:.4f}) | Daily S-Naive MAE={h2op['daily_snaive_aligned']['mae_mw']:.2f} MW, RMSE={h2op['daily_snaive_aligned']['rmse_mw']:.2f}, Bias={h2op['daily_snaive_aligned']['mean_bias_mw']:+.2f}",
                f"  - Note: {summary['fresh_clone_note']}",
            ]
        )
    return "\n".join(lines)


def main(argv: Optional[Iterable[str]] = None) -> int:
    """CLI entry point for offline benchmark verification."""
    parser = argparse.ArgumentParser(description="Verify frozen SE3 benchmark datasets offline.")
    parser.add_argument("--json", action="store_true", help="Print verification summary as JSON.")
    parser.add_argument("--actual-parquet", type=Path, default=None, help="Optional override path for [6.1.A] Parquet.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    summary = run_verification(actual_parquet_path=args.actual_parquet)
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(format_text_report(summary))
    return 0 if summary.get("status") == "COMPLETE" else 2


if __name__ == "__main__":
    raise SystemExit(main())
