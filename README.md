# Data-Driven Grid Load Forecasting for Operational Planning

[![Status: Complete](https://img.shields.io/badge/Status-Complete%20-brightgreen.svg)](#)
[![Data Source: ENTSO-E](https://img.shields.io/badge/Data%20Source-ENTSO--E%20Transparency%20Platform-blue.svg)](https://transparency.entsoe.eu/)
[![Geographic Scope: Sweden SE3](https://img.shields.io/badge/Bidding%20Zone-Sweden%20SE3-green.svg)](#)
[![Tests: 68 Passing](https://img.shields.io/badge/Tests-68%2F68%20Passing-brightgreen.svg)](#)

## 1. Project Identity & Research Question

* **Working Title:** Data-Driven Grid Load Forecasting for Operational Planning
* **Author:** Mohana Kamineni (Individual Research Project)
* **Direction:** Applied energy time-series forecasting under verified temporal and institutional data constraints
* **Research Focus:** Hourly electricity demand forecasting, data provenance, continuity auditing, and information-boundary evaluation for Swedish bidding zone SE3

### Core Research Question
> **How accurately can short-term electricity demand in the Swedish SE3 bidding zone be forecast from historical load patterns, and how does forecast performance change across prediction horizons and operating conditions?**

The primary research objective is to establish the empirical usefulness and limitations of historical-load and calendar information across operational horizons under strict anti-leakage controls.

---

## 2. Methodological Foundation: Temporal Audit

Prior to baseline or model development, the dataset underwent a forensic audit (**Provenance and Temporal Validity Audit**; full retrospective verification documented in [`docs/data_provenance_and_quality.md`](docs/data_provenance_and_quality.md)):

1. **Gate 0.1 — Provenance & Regulatory Status:** ENTSO-E Transparency Platform data under Regulation (EU) No 543/2013 (Articles 6.1.a & 6.1.b) for Sweden bidding zone SE3 (`10Y1001A1001A46L`; raw unit code `MAW`). All 8 locally archived yearly XML pulls carry `<revisionNumber>1</revisionNumber>` retrieved `2026-09-24`. *(Retrospective erratum: `reports/gate0_audit_report.md` originally stated that SHA-256 checksums were archived with raw XMLs; SHA-256 checksums were first captured retrospectively on `2026-12-04` in `docs/data_provenance_and_quality.md`.)*
2. **Gate 0.2 — Timezone & DST Integrity (HARD GATE):** Canonical timeline is timezone-aware UTC with `Europe/Stockholm` reference. All 8 Daylight Saving Time transitions across 2022–2025 are intact (24 physical UTC hours per transition day; 23 local wall-clock hours in spring, 25 in autumn).
3. **Gate 0.3 — Timestamp Continuity & Gap Analysis:** 
   - Core study scope restricted to **Option B: 2022-01-01 00:00 UTC through 2024-12-31 23:00 UTC** ($N = 26,304$ physical hours). Full acquired data (`2022–2025`) totals 37,154 rows in `[6.1.A]` and 36,737 rows in `[6.1.B]`, with 2025 quarantined due to the transition from hourly (`PT60M`) to 15-minute (`PT15M`) market resolution on `2025-12-01 23:00 UTC`.
   - Core `[6.1.A]` actual load contains **26,261 observed** and **43 missing hours (0.1635%)** (Train: 25, Val: 11, Test: 7; 0 duplicates; 0 NaN or non-positive values; range 5,198–16,747 MW). All 43 gaps are isolated 1-hour drops (min separation: 7h), with 0 pairwise collisions across $\binom{43}{2} = 903$ pairs for offsets $\{1, 23, 24, 144, 167, 168\}$, proving **172 distinct affected post-warmup rows**.
   - Core `[6.1.B]` day-ahead forecast contains **26,237 observed** and **67 missing hours (0.2547%)** (Train: 46, Val: 12, Test: 9), with **0 simultaneous dual dropouts** across the two series.
4. **Gate 0.4 — Artificial-Data & Interpolation Audit:** Detected zero flatlines $> 1$ hour (`0.0000%` consecutive duplicate rate) and zero multi-step linear interpolations ($\ge 4$h). Asymmetric positive tail in first differences aligns with morning load ramp physics (83.83% of $>500$ MW ramps occur at 06:00–08:00 local time). *(Note: structural telemetry diagnostics exclude specific artificial-series artifacts but do not independently prove metering calibration accuracy.)*
5. **Gate 0.5 — Information Boundary & Operational Benchmark:** Documents the statutory `D-1 10:00 CET` publication deadline under Art. 6.1.b for ENTSO-E Day-ahead Forecast `[6.1.B]` (14–38h lead time for day $D$), noting that archived XMLs do not log empirical submission timestamps.

---

## 3. Dataset Specification

| Parameter | Specification | Official Reference / Code |
| :--- | :--- | :--- |
| **Authoritative Source** | ENTSO-E Transparency Platform | Regulation (EU) No 543/2013 |
| **Bidding Zone** | Sweden SE3 (Stockholm / Southern Central) | EIC: `10Y1001A1001A46L` (`SE_3`) |
| **Target Series** | Actual Total Load [6.1.A] | `documentType=A65`, `processType=A16` |
| **External Benchmark** | Day-ahead Total Load Forecast [6.1.B] | `documentType=A65`, `processType=A01` |
| **Core Temporal Scope** | 2022-01-01 00:00 UTC to 2024-12-31 23:00 UTC | 3 Complete Calendar Years (26,304 hours) |
| **Temporal Resolution** | Hourly | `PT60M` |
| **Physical Units** | Megawatts | `MW` |

---

## 4. Experimental Design & Frozen Protocol

### Chronological Splitting
Evaluation strictly follows non-overlapping chronological partitions with zero random splitting:
* **Train:** 2022-01-01 00:00 UTC → 2023-12-31 23:00 UTC (168h warmup applied)
* **Validation:** 2024-01-01 00:00 UTC → 2024-06-30 23:00 UTC
* **Final Test:** 2024-07-01 00:00 UTC → 2024-12-31 23:00 UTC (**Evaluated blind, exactly once**)

**Partition Rule:** For every evaluated pair $(t, t+h)$, both forecast origin $t$ and target $t+h$ must belong strictly to the partition.

### Target & Feature Handling Rules
* **Target Integrity:** Ground-truth targets ($y_{t+h}$) are **never imputed**. Rows with missing targets are strictly excluded from training and evaluation.
* **Causal Feature Forward-Fill:** Forward-filling missing load observations is permitted strictly for lag-feature generation ($x_t^{\text{lag}}$) using antecedent values ($y \le t$).
* **Zero Future Lookahead:** Every observed-load feature satisfies $\text{source\_timestamp} \le t$.

### Model Formulation
Four independent direct forecasting models ($X_t \to y_{t+h}$) for horizons $h \in \{1, 6, 24, 168\}$ hours using `sklearn.ensemble.HistGradientBoostingRegressor` with strictly frozen hyperparameters:
* `loss="squared_error"`, `learning_rate=0.05`, `max_iter=150`, `max_leaf_nodes=31`, `min_samples_leaf=20`, `l2_regularization=1.0`, `random_state=42`, `early_stopping=False`.

### Frozen 21-Feature Set
* **10 Historical Load Lags:** `lag_0` ($y_t$), `lag_1`, `lag_2`, `lag_3`, `lag_6`, `lag_12`, `lag_24`, `lag_48`, `lag_72`, `lag_168`.
* **5 Rolling Statistics:** `rolling_mean_6h`, `rolling_mean_24h`, `rolling_mean_168h`, `rolling_std_24h`, `rolling_std_168h` (all ending strictly at origin $t$).
* **5 Target Calendar Features:** `hour_of_day`, `day_of_week`, `day_of_month`, `month`, `is_weekend` (evaluated at target $t+h$).
* **1 Holiday Feature:** `is_public_holiday` (Swedish statutory holidays plus de facto reduced-activity days, evaluated at target $t+h$).

> **Frozen Calendar Limitation (Retrospective Diagnostic):** `src/features/calendar.py` derives all 6 calendar features directly from UTC target timestamps rather than `Europe/Stockholm` local timestamps. Across the 26,304 canonical `2022–2024` hours, UTC vs. `Europe/Stockholm` differs on **100.0% (`26,304/26,304`)** of `hour_of_day`, **6.61% (`1,740/26,304`)** of `day_of_week` and `day_of_month`, and **0.38% (`101/26,304`)** of `is_public_holiday` (consistent across the `26,261` observed rows and `4,385` `h=24` test targets). The frozen implementation was preserved unmodified; whether local-time conversion would improve accuracy was not tested.

---

## 5. Empirical Results

### 5.1. Final Blind Test Evaluation (2024 H2 Out-of-Sample)
Evaluated on strictly identical origin sets (`set(gbdt_origins) == set(baseline_origins)`):

| Horizon | Evaluated $N$ | GBDT MAE (MW) | GBDT RMSE (MW) | GBDT MAPE (%) | GBDT Bias (MW) | Best Baseline Model | Best Baseline MAE | Diff vs Best (MW) | % Improvement |
| :---: | :---: | :---: | :---: | :---: | :---: | :--- | :---: | :---: | :---: |
| **1h** | 4,408 | **101.27** | 134.69 | **1.15%** | -0.22 | Persistence | 231.94 | **-130.67** | **+56.34%** |
| **6h** | 4,403 | **275.56** | 361.72 | **3.07%** | -18.90 | Daily Seasonal-Naive | 488.13 | **-212.57** | **+43.55%** |
| **24h** | 4,385 | **334.92** | 469.22 | **3.64%** | -36.53 | Daily Seasonal-Naive | 488.25 | **-153.33** | **+31.40%** |
| **168h** | 4,241 | **559.74** | 779.27 | **6.01%** | -176.51 | Weekly Seasonal-Naive | 604.48 | **-44.74** | **+7.40%** |

### 5.2. Operational Day-Ahead Benchmark Comparison (2024 H2, $h=24$)

| Forecasting System | Operational Lead Time | MAE (MW) | RMSE (MW) | MAPE (%) | Mean Bias (MW) | Pearson $r$ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **ENTSO-E Day-ahead Forecast [6.1.B]** *(N = 4,376)* | **14–38 hours** (D-1 10:00 CET) | **230.79** | **299.73** | **2.55%** | **+41.43** | **0.9874** |
| **GBDT ($h=24$)** *(preserved report `N = 4,385` / aligned `N = 4,376`)* | 24 hours | 334.92 / **334.98** | 469.22 / **469.38** | 3.64% / **3.64%** | -36.53 / **-36.61** | **0.9682** *(N=4,376)* |
| **Daily Seasonal-Naive ($h=24$)** *(preserved `N = 4,385` / aligned `N = 4,376`)* | 24 hours | 488.25 / **488.16** | 687.88 / **687.91** | 5.39% / **5.39%** | +18.68 / **+18.21** | — |

*(Note: Preserved `reports/gbdt_test_evaluation_report.md` Section 3 listed GBDT and Daily Seasonal-Naive from `N = 4,385` test hours alongside `N = 4,376` ENTSO-E hours; aligned `N = 4,376` values are shown alongside as a retrospective correction. The comparison is non-equivalent because `[6.1.B]` is issued under a statutory `D-1 10:00 CET` deadline rather than rolling `t = T - 24` origins, and no exogenous weather ablation was performed in this repository.)*

### 5.3. H1 Validation vs. H2 Test Comparison
H1 Validation (`2024-01-01` to `2024-06-30`, winter heating regime) and H2 Blind Test (`2024-07-01` to `2024-12-31`, summer-to-autumn regime) represent distinct seasonal regimes evaluated without retraining or hyperparameter tuning:

| Horizon | H1 Val $N$ | H1 Val GBDT MAE | H2 Test $N$ | H2 Test GBDT MAE | Absolute Change | H1 % Impr vs Baseline | H2 % Impr vs Baseline |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1h** | 4,356 | 116.80 MW | 4,408 | 101.27 MW | -15.53 MW | +50.69% | +56.34% |
| **6h** | 4,351 | 367.32 MW | 4,403 | 275.56 MW | -91.76 MW | +39.65% | +43.55% |
| **24h** | 4,333 | 499.08 MW | 4,385 | 334.92 MW | -164.16 MW | +18.18% | +31.40% |
| **168h** | 4,190 | 733.48 MW | 4,241 | 559.74 MW | -173.74 MW | +17.78% | +7.40% |

### 5.4. Core Empirical Findings
1. **Consistent Baseline Outperformance:** A historical-load-only GBDT outperformed persistence and seasonal-naive baselines on both H1 validation (`+50.69%` at 1h) and unseen H2 test data (`+56.34%` at 1h, `+43.55%` at 6h, `+31.40%` at 24h), with smaller relative gains at one week (`+7.40%` at 168h).
2. **Horizon Dynamics:** Load-and-calendar autoregressive features degrade sharply by `h=168h` (`-176.51 MW` mean test bias), where sustained multi-day load regimes diverge from 1-to-7 day historical patterns.
3. **Operational Reference:** The ENTSO-E Day-ahead Forecast `[6.1.B]` achieves `230.79 MW` MAE (`2.55%` MAPE, $r=0.9874$) on the shared `2024 H2` `N=4,376` window, establishing an external operational reference without asserting causal attribution to unobserved weather inputs.

---

## 6. Repository Structure

```
p4-grid-load-forecasting/
├── config/
│   ├── __init__.py
│   └── settings.py               # Paths, parameters, EIC codes, frozen settings
├── data/
│   ├── raw/                      # Gitignored raw XML responses from ENTSO-E API (local only)
│   ├── processed/                # [6.1.B] Parquet tracked (CC BY 4.0); [6.1.A] Parquet gitignored
│   └── metadata/                 # Query manifests, timestamps, UTF-8 byte sizes
├── docs/
│   ├── data_provenance_and_quality.md # Retrospective provenance, SHA-256s, & errata
│   ├── gate0_spec.md             # Gate 0 mathematical and regulatory criteria
│   └── entsoe_access_guide.md    # API registration and access guide
├── scripts/
│   └── verify_frozen_benchmark.py # Training-free offline verification script
├── reports/
│   ├── figures/                  # Gate 0 diagnostic plots (ACF, differences)
│   ├── gate0_audit_report.md     # Gate 0 provenance & temporal audit report
│   ├── baseline_evaluation_report.md  # Phase 1 baseline evaluation report
│   ├── gbdt_validation_report.md      # Phase 2 validation & diagnostics report
│   └── gbdt_test_evaluation_report.md # Phase 2 blind test evaluation report
├── src/
│   ├── audit/                    # Gate 0 audit engine (provenance, DST, continuity)
│   ├── baselines/                # Non-learned baselines (Persistence, S-Naive)
│   ├── data/                     # Ingestion, client, XML parser
│   ├── features/                 # Frozen 21-feature pipeline & Swedish calendar
│   └── models/                   # Frozen GBDT engine & evaluation runners
├── tests/                        # 68 automated unit, regression, and verification tests
├── LICENSE                       # MIT License
├── requirements.txt              # Environment dependencies
├── walkthrough.md                # Comprehensive end-to-end walkthrough
└── README.md
```

---

## 7. Getting Started & Reproducibility

### Prerequisites & Independent Dataset Acquisition
* Python 3.10+
* **Actual Total Load `[6.1.A]` Required Locally:** While `data/processed/real_se3_day_ahead_forecast_6_1_b_2022_2025.parquet` (`[6.1.B]`) is tracked in Git under CC BY 4.0, `data/processed/real_se3_actual_load_6_1_a_2022_2025.parquet` (`[6.1.A]`) is excluded from Git redistribution under ENTSO-E Terms of Use Clause 3.1. Before running data-dependent evaluations, acquire `[6.1.A]` directly from the ENTSO-E Transparency Platform by following [`docs/entsoe_access_guide.md`](docs/entsoe_access_guide.md) (`python -m src.data.acquire` or manual portal CSV export).
* **Upstream Settlement Revision Caveat:** Fresh downloads from ENTSO-E may differ slightly from the frozen `2026-09-24` (`revisionNumber=1`) study snapshot (`SHA-256: 37492c997d528aaeb38d5dff09a66879d5a4fdad2b939fdcecf70fffdcce9450`) due to subsequent source settlement updates.

### Installation
```bash
pip install -r requirements.txt
```

### Run Offline Verification
```bash
python scripts/verify_frozen_benchmark.py
```
Dynamically checks SHA-256 digests, core continuity, 2025 `PT15M` cutover, UTC calendar discrepancies, and training-free baseline/`[6.1.B]` comparisons from tracked/local Parquet files.
* **Without local `[6.1.A]` Parquet (fresh clone):** Reports `PARTIAL_MISSING_ACTUAL_LOAD` (exit code `2`), verifies tracked `[6.1.B]` and manifests, explicitly lists all unavailable `[6.1.A]` and joint benchmark checks, and prints acquisition instructions.
* **With local `[6.1.A]` Parquet:** Completes full training-free verification (`EXIT CODE: 0`). Reproducing learned GBDT metrics separately requires executing [`src/models/gbdt.py`](src/models/gbdt.py); raw XML manifest checks require gitignored local `data/raw/*.xml`.

### Run Test Suite
* **With local `[6.1.A]` acquired (full suite — 68 tests):**
  ```bash
  pytest tests/ -v
  ```
  Runs all 68 tests (63 original pipeline/audit/baseline tests + 5 offline verification tests; note that tests verify data, causality, continuity, and baseline invariants rather than `src/models/gbdt.py` training convergence, and `tests/test_artifact_provenance_regression.py` writes synthetic PNG plots to `reports/figures/` if executed in-place).
* **Without `[6.1.A]` on a fresh clone:** Full reproducibility is **not** available without `[6.1.A]`. Running `pytest tests/ -v` cleanly skips the **4** data-dependent tests that require local `[6.1.A]` data (`test_baselines.py`: `test_affected_row_union_equals_172`, `test_missing_timestamp_offset_collisions_zero`; `test_features.py`: `test_missing_target_reconciliation_all_partitions_and_horizons`; `test_verify_frozen_benchmark.py`: `test_tracked_parquet_continuity_measurements_and_alignment`), while all **64** independent synthetic-data and unit tests pass (**64 passed, 4 skipped, 0 failures**).
  ```bash
  pytest tests/ -v
  ```

### Inspect Reports & Documentation
* Provenance, Licensing, Checksums & Retrospective Errata: [`docs/data_provenance_and_quality.md`](docs/data_provenance_and_quality.md)
* ENTSO-E Access & Acquisition Guide: [`docs/entsoe_access_guide.md`](docs/entsoe_access_guide.md)
* Gate 0 Audit: [`reports/gate0_audit_report.md`](reports/gate0_audit_report.md)
* Baseline Evaluation: [`reports/baseline_evaluation_report.md`](reports/baseline_evaluation_report.md)
* GBDT Validation Diagnostics: [`reports/gbdt_validation_report.md`](reports/gbdt_validation_report.md)
* Final Blind Test Evaluation: [`reports/gbdt_test_evaluation_report.md`](reports/gbdt_test_evaluation_report.md)

---

## 8. Methodological Readiness & Integrity Statement

* **Mathematical & Temporal Rigor:** Verified UTC continuity, 2025 `PT15M` quarantine, zero pairwise collisions across 43 actual-load missing timestamps (172 affected rows), and causal lag enforcement; documented UTC calendar limitation transparently.
* **Engineering & Reproducibility:** Modular pipeline (`src/`) with 68 passing automated tests (when local `[6.1.A]` is acquired; synthetic/unit subset runnable independently) and offline verification (`scripts/verify_frozen_benchmark.py`).
* **Credential & Redistribution Hygiene:** Zero credentials logged or committed (`.env` and `data/raw/` gitignored); `[6.1.A]` removed from Git index and `.gitignore`-excluded while retaining `[6.1.B]` under CC BY 4.0 attribution.
* **Empirical Integrity:** Pre-commitment recorded; blind H2 evaluation run without post-hoc retuning; historical reports preserved verbatim with explicit retrospective errata.

---

## 9. License & Data Terms

* **Code & Documentation (MIT):** The original source code, tests, scripts, and documentation in this repository are licensed under the [MIT License](LICENSE). The MIT License does **not** apply to third-party ENTSO-E datasets.
* **Official Governing Documents:** ENTSO-E Transparency Platform [List of Data Available for Free Re-Use (18 Oct 2023)](https://transparencyplatform.zendesk.com/hc/en-us/article_attachments/40921869379729) and [Terms of Use (29 Mar 2023 / effective 1 Nov 2023)](https://transparencyplatform.zendesk.com/hc/en-us/article_attachments/40921869376401).
* **Day-Ahead Total Load Forecast `[6.1.B]` (`CC BY 4.0`):** `data/processed/real_se3_day_ahead_forecast_6_1_b_2022_2025.parquet` originates from the ENTSO-E Transparency Platform (Regulation (EU) No 543/2013 Art. 6.1.b; Sweden SE3 `10Y1001A1001A46L`; `documentType=A65`, `processType=A01`) and is explicitly covered under **Creative Commons Attribution 4.0 International (`CC BY 4.0`)** as Item 1 of ENTSO-E's Free Re-Use List. Attribution: *ENTSO-E Transparency Platform (Sweden SE3 / Svenska kraftnät)*. Transformations applied (`src/data/ingest.py`): XML `<Point>` indices converted to UTC timestamps (`period_start + (position - 1) * delta`), deduplicated keeping first occurrence, sorted chronologically, and exported unmodified as Apache Parquet (raw XML unit code `MAW`).
* **Actual Total Load `[6.1.A]` (Not Included in Free Re-Use List):** Under Art. 6.1.a (`documentType=A65`, `processType=A16`), Actual Total Load `[6.1.A]` is omitted from ENTSO-E's Free Re-Use List, and Terms of Use Clause 3.1 requires respect for the primary owner's intellectual property rights and prior permission where applicable. Because unrestricted public redistribution permission has not been established, `real_se3_actual_load_6_1_a_2022_2025.parquet` is excluded from Git tracking and must be acquired independently by repository users (see [`docs/entsoe_access_guide.md`](docs/entsoe_access_guide.md)).
