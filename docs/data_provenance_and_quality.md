# Data Provenance, Quality, and Retrospective Verification

This companion document consolidates the institutional provenance, cryptographic verification, temporal continuity findings, redistribution review, and retrospective errata for Project P4 (`SE3 Grid-Load Forecasting`). All historical predictions, model parameters, features, and primary evaluation reports (`reports/*.md`) remain frozen and unmodified.

Reproducible verification from the tracked Parquet files can be executed offline without model retraining via:

```bash
python scripts/verify_frozen_benchmark.py
```

---

## 1. Source Registry

| Attribute | Verified Specification |
| :--- | :--- |
| **Platform** | ENTSO-E Transparency Platform (`https://web-api.tp.entsoe.eu/api`) |
| **Regulatory Mandate** | Commission Regulation (EU) No 543/2013, Articles 6.1.a and 6.1.b |
| **Primary Target Series** | Actual Total Load `[6.1.A]` (`documentType=A65`, `processType=A16`) |
| **External Benchmark Series** | Day-ahead Total Load Forecast `[6.1.B]` (`documentType=A65`, `processType=A01`) |
| **Bidding Zone** | Sweden SE3 (`10Y1001A1001A46L`; TSO reporting context: Svenska kraftnät) |
| **Measurement Units** | Raw XML / Parquet unit code: `MAW` (IEC code for megawatt, rendered as `MW` in reports) |
| **Acquired Coverage (UTC)** | `2022-01-01 00:00:00+00:00` through `2025-12-31 23:45:00+00:00` |
| **Modelling Core Scope (Option B)** | `2022-01-01 00:00:00+00:00` through `2024-12-31 23:00:00+00:00` ($N = 26,304$ hours) |
| **Retrieval Window (UTC)** | `2026-09-24T12:28:43Z` to `2026-09-24T12:29:21Z` (recorded across 8 yearly manifests) |
| **XML Revision Numbers** | `<revisionNumber>1</revisionNumber>` across all 8 locally archived yearly XML files |

### Access Requirements and Reconstruction Limitations
* **API & Portal Access (Historical & Current):** Both at acquisition (`2026-09-24`) and upon current verification (`2026-12`), ENTSO-E Transparency Platform account registration is free, while programmatic REST API token activation requires emailing `transparency@entsoe.eu` (subject: `Restful API access`) to enable token generation under *My Account* (see [`docs/entsoe_access_guide.md`](entsoe_access_guide.md)). Manual File Library / web exports remain available interactively. Credentials stay in local `.env` files and are excluded from version control.
* **Single-Snapshot Limitation:** Only one retrieval snapshot (`revisionNumber=1`, pulled `2026-09-24`) exists locally; settlement revisions after delivery or subsequent ENTSO-E upstream restatements cannot be compared empirically within this archive.
* **Tracked vs. Local-Only Artifacts:** Because `data/raw/*.xml` and `data/processed/*.csv` are excluded by `.gitignore`, a fresh clone receives the two processed Parquet datasets (`data/processed/*.parquet`) and the eight metadata JSON files (`data/metadata/*_manifest.json`), but not the raw XML source responses.

---

## 2. Cryptographic Provenance (Retrospective Verification)

> **Retrospective Erratum — Checksum Archiving Claim:** [`reports/gate0_audit_report.md`](../reports/gate0_audit_report.md#L59) originally stated that *"SHA-256 checksums and raw XML responses are permanently archived in `data/raw/`."* In fact, original acquisition (`2026-09-24`) saved XML responses and JSON manifests containing UTF-8 payload byte lengths (`file_size_bytes`), **without** computing or saving cryptographic hashes. The SHA-256 digests below were captured retrospectively on `2026-12-04`.

### Tracked vs. Locally Archived Processed Datasets (`data/processed/`)

> **Git Tracking & Licensing Distinction:** `real_se3_day_ahead_forecast_6_1_b_2022_2025.parquet` (`[6.1.B]`) is tracked in Git under **CC BY 4.0** (ENTSO-E Free Re-Use List Item 1). `real_se3_actual_load_6_1_a_2022_2025.parquet` (`[6.1.A]`) was removed from the Git index and added to `.gitignore` because `[6.1.A]` is omitted from the Free Re-Use List (Terms of Use Clause 3.1). Both local Parquet files remain byte-identical on the original workbench.

| Processed Parquet File | Git Status | License / Terms | Size (Bytes) | Retrospective SHA-256 Digest |
| :--- | :---: | :--- | :---: | :--- |
| `real_se3_actual_load_6_1_a_2022_2025.parquet` | Excluded (`.gitignore`; local only) | Standard ENTSO-E Terms (Clause 3.1; redistribution unestablished) | 446,157 | `37492c997d528aaeb38d5dff09a66879d5a4fdad2b939fdcecf70fffdcce9450` |
| `real_se3_day_ahead_forecast_6_1_b_2022_2025.parquet` | Tracked in Git | **CC BY 4.0** (ENTSO-E Free Re-Use List, Item 1) | 436,176 | `ab9f2b55484d647093ea9c436cb344ceebde17d8ae537cb5b76266fdfcf5e6aa` |

### XML-to-Parquet Transformation Pipeline (`src/data/acquire.py`, `src/data/ingest.py`)
Both Parquet files were constructed identically from yearly `GL_MarketDocument` XML payloads (`2022–2025`):
1. Extracted bidding-zone `area_code` (`10Y1001A1001A46L`), measurement unit code (`MAW`), and block resolution (`PT60M` / `PT15M`).
2. Computed physical UTC timestamps for each `<Point>` as `timestamp_utc = period_start + (position - 1) * delta` (`1h` for `PT60M`, `15min` for `PT15M`), keeping floating-point quantities in column `load_mw`.
3. Concatenated the 4 yearly DataFrames, dropped duplicate timestamps (`keep="first"`), sorted chronologically on the UTC `DatetimeIndex`, and serialized to Apache Parquet (zero value imputation or resampling applied).

### Locally Archived Raw XML Responses (`data/raw/`, gitignored)

All 8 manifests in `data/metadata/` store the UTF-8 string length at download time (`manifest_file_size_bytes`), whereas Windows text-mode writing converted `\n` to `\r\n` on disk (`local_disk_bytes`). Normalizing `\r\n` back to `\n` matches `manifest_file_size_bytes` identically for 8/8 files:

| Manifest & Year | Retrieved (UTC) | XML `revisionNumber` | Manifest UTF-8 Bytes (LF) | On-Disk XML Bytes (CRLF) | Retrospective On-Disk SHA-256 Digest |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `actual_load_6_1_a` (2022) | `20260924T122843Z` | `1` | 1,062,055 | 1,097,073 | `28569b4b7899659f60cf003920c7d9a2604ea399f9ddb322c75a5b48352edf1b` |
| `actual_load_6_1_a` (2023) | `20260924T122846Z` | `1` | 1,062,324 | 1,097,346 | `7b803b8318a32ab448ca037f63eb7c880d572ff5b48dab2f201b7ba1a622bf41` |
| `actual_load_6_1_a` (2024) | `20260924T122848Z` | `1` | 1,064,395 | 1,099,489 | `68b29f15c5753a830052a813293ce617b3ba52aa8932384620d4fc800cb76b30` |
| `actual_load_6_1_a` (2025) | `20260924T122850Z` | `1` | 1,322,042 | 1,365,651 | `b49c1cf05c2dd54da441b44f743fabb541968da6a132c250b782ebde8a2f4144` |
| `day_ahead_forecast_6_1_b` (2022) | `20260924T122853Z` | `1` | 1,060,551 | 1,095,517 | `4a68fc9bd4dc5adad11ff82176f8f49b5dbe5fd0abe48de72fa878c497188258` |
| `day_ahead_forecast_6_1_b` (2023) | `20260924T122917Z` | `1` | 1,061,374 | 1,096,364 | `2b5a977860d8586978f46576fc5c70fa78ec2330b2bc1fd38bdf9214ce55a148` |
| `day_ahead_forecast_6_1_b` (2024) | `20260924T122919Z` | `1` | 1,064,013 | 1,099,095 | `a92cd0222546ba714ef09ca8f405baa7b5b4913df739948ba0fe0af46f33c4e0` |
| `day_ahead_forecast_6_1_b` (2025) | `20260924T122921Z` | `1` | 1,274,418 | 1,316,462 | `94ffed6e3778bff615a59eb399303c72f3758dd6586823ae3a3c6214613b8b3f` |

---

## 3. Data Availability & Temporal Integrity (`scripts/verify_frozen_benchmark.py`)

### Acquired Records Across 2022–2025
* **Actual Load `[6.1.A]` (`37,154` total rows):** `2022` = 8,747 (`PT60M`), `2023` = 8,748 (`PT60M`), `2024` = 8,766 (`PT60M`), `2025` = 10,893 (`8,029` `PT60M` through `2025-12-01 22:00:00+00:00`, followed by `2,864` `PT15M` starting `2025-12-01 23:00:00+00:00`; missing `10` hourly and `20` quarter-hour points = `15.0` physical hours).
* **Day-Ahead Forecast `[6.1.B]` (`36,737` total rows):** `2022` = 8,734 (`PT60M`), `2023` = 8,740 (`PT60M`), `2024` = 8,763 (`PT60M`), `2025` = 10,500 (`8,022` `PT60M` + `2,478` `PT15M`; missing `17` hourly and `406` quarter-hour points = `118.5` physical hours).
* **Rationale for Excluding 2025 from the Core Study:** On `2025-12-01 23:00 UTC` (`2025-12-02 00:00 CET`), the observed series transitions from 60-minute (`PT60M`) to 15-minute (`PT15M`) market time units (corresponding to the Nordic 15-minute MTU transition documented in Gate 0). Mixing raw sub-hourly and hourly series—or resampling them without a separate study protocol—would violate uniform 1-hour physical lag spacing and comparability; therefore 2025 remains quarantined as future extension material.

### 2022–2024 Modelling Core ($N = 26,304$ Expected UTC Hours)
* **Missing Timestamps vs. Missing Measurements vs. Invalid Values:**
  * *Missing timestamps* reflect hours omitted entirely from the canonical UTC hourly index: **43 missing hours (`0.1635%`)** in Actual Load `[6.1.A]` (`26,261` observed; `0` duplicates; Train = 25 / 0.1427%, Validation = 11 / 0.2518%, Test = 7 / 0.1585%) and **67 missing hours (`0.2547%`)** in Day-ahead Forecast `[6.1.B]` (`26,237` observed; `0` duplicates; Train = 46 / 0.2626%, Validation = 12 / 0.2747%, Test = 9 / 0.2038%).
  * *Missing measurement values (`NaN` among observed rows):* **0** in both series (`26,261` and `26,237` valid numeric rows).
  * *Non-positive / out-of-range measurements (`<= 0 MW`):* **0** in both series (full `2022–2025` range: `5,198.0` to `16,747.0 MW` for `[6.1.A]`; `5,516.0` to `15,827.0 MW` for `[6.1.B]`).
* **Cross-Series Missingness Overlap:** All `43/43` missing `[6.1.A]` hours have published `[6.1.B]` values, and all `67/67` missing `[6.1.B]` hours have observed `[6.1.A]` values (`0` simultaneous dual dropouts). Forecast `[6.1.B]` values are **never** substituted as synthetic actual ground-truth targets; missing `y` hours remain un-imputed and excluded from training/evaluation.

---

## 4. Measurement-Quality Limitations

* **Original Gate 0 Checks (`src/audit/`):** Covered regulatory provenance (`0.1`), 8/8 DST transitions across UTC and `Europe/Stockholm` (`0.2`), timestamp continuity & 43-gap pairwise collision proofs (`0.3`), and structural artificial-data checks (`0.4`: consecutive duplicate rate `0.0000%`, max flatline `1h`, 0 multi-step linear interpolation spans $\ge 4$h, 53 3-point sequences compatible with integer MW quantization, lag-1/24/48/168 autocorrelation, and diurnal morning ramp checks).
* **Retrospective Diagnostics (`scripts/verify_frozen_benchmark.py`):** Added automated `NaN`/non-positive value scans, distribution quantiles, cross-series overlap accounting (`6.1.A` vs `6.1.B`), `N = 4,376` aligned operational comparison verification, cryptographic checksums, and UTC calendar mismatch quantification.
* **Evidentiary Boundary:** Positive ranges, physical diurnal autocorrelation, and absence of multi-step linear interpolation rule out specific artificial-series failure modes, **but do not independently establish metering calibration accuracy or physical ground-truth completeness** beyond Svenska kraftnät's ENTSO-E submissions.

---

## 5. Authoritative Licensing, Attribution, and Redistribution Policy

* **Repository Software License:** This repository's MIT License (`LICENSE`) applies **solely** to original source code, tests, scripts, and project documentation—not to third-party ENTSO-E Transparency Platform datasets.
* **Authoritative ENTSO-E Legal Sources (Inspected `2026-12`):**
  * ENTSO-E *List of Data Available for Free Re-Use* (dated `18 October 2023`): `https://transparencyplatform.zendesk.com/hc/en-us/article_attachments/40921869379729`
  * ENTSO-E Transparency Platform *Terms of Use* (approved `29 March 2023`, applicable from `1 November 2023`): `https://transparencyplatform.zendesk.com/hc/en-us/article_attachments/40921869376401`
* **Separate Licensing Treatment:**
  * **Day-Ahead Total Load Forecast `[6.1.B]` (`A65` / `A01`):** Explicitly included as **Item 1** on ENTSO-E's Free Re-Use List under **Creative Commons Attribution 4.0 International (`CC BY 4.0`)**. Accordingly, `data/processed/real_se3_day_ahead_forecast_6_1_b_2022_2025.parquet` is retained in Git with formal attribution to the ENTSO-E Transparency Platform (Svenska kraftnät / Sweden SE3 `10Y1001A1001A46L`) and disclosure of XML-to-Parquet normalization transformations (`src/data/ingest.py`, Section 2 above).
  * **Actual Total Load `[6.1.A]` (`A65` / `A16`):** **Not included** in the Free Re-Use List. Clause 3.1 of the ENTSO-E Terms of Use requires respect for the primary owner's intellectual property rights and prior permission where applicable. Accordingly, unrestricted public redistribution permission for `[6.1.A]` has **not** been established (without characterizing reuse as categorically illegal), and `data/processed/real_se3_actual_load_6_1_a_2022_2025.parquet` has been removed from the Git index (`git rm --cached`) and ignored via `.gitignore`.
* **Fresh-Clone Independent Acquisition & Revision Notice:** Repository users cloning after index removal must independently obtain `[6.1.A]` from ENTSO-E using [`docs/entsoe_access_guide.md`](entsoe_access_guide.md) (`python -m src.data.acquire`). Because ENTSO-E updates published series after market settlement and revisions, fresh pulls may differ slightly from the frozen `2026-09-24` (`revisionNumber=1`) study snapshot (`SHA-256: 37492c997d528aaeb38d5dff09a66879d5a4fdad2b939fdcecf70fffdcce9450`).
* **Git History Exposure Note:** Because `[6.1.A]` (`real_se3_actual_load_6_1_a_2022_2025.parquet`) was committed in historical commits prior to final publication reconciliation, removing it from `.git` history requires an explicitly authorized history-rewrite / force-push operation (tracked separately outside unapproved edits).

---

## 6. Retrospective Errata: Operational Comparison & UTC Calendar

### A. Operational Comparison Alignment (`N = 4,385` vs `N = 4,376`)
In [`reports/gbdt_test_evaluation_report.md`](../reports/gbdt_test_evaluation_report.md#L33-L40), Section 3 reports ENTSO-E `[6.1.B]` on the `N = 4,376` 2024 H2 `h=24` hours where `[6.1.B]` exists, while printing `GBDT (h=24)` (`334.92 MW`) and hardcoding `Daily Seasonal-Naive` (`488.25 MW`) from the full `N = 4,385` H2 `h=24` evaluation set (9 hours differ because `[6.1.B]` has 9 missing timestamps in 2024 H2). Recomputing all three strictly on the identical **`N = 4,376` aligned subset** yields:

| Forecasting System (`2024 H2`, `h=24` / Operational Window) | Original Report `N` & MAE | Retrospective Aligned `N = 4,376` MAE | RMSE (MW) | MAPE (%) | Mean Bias (MW) | Pearson $r$ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **ENTSO-E Day-ahead Forecast `[6.1.B]`** *(14–38h, D-1 10:00 CET deadline)* | `N=4,376` (`230.79`) | **230.79 MW** | 299.73 | 2.55% | +41.43 | 0.9874 |
| **Frozen GBDT (`h=24`)** *(rolling `t = T - 24`)* | `N=4,385` (`334.92`) | **334.98 MW** | 469.38 | 3.64% | -36.61 | 0.9682 |
| **Daily Seasonal-Naive (`h=24`)** *(rolling `t = T - 24`)* | `N=4,385` (`488.25`) | **488.16 MW** | 687.91 | 5.39% | +18.21 | — |

*(Note: Training-free metrics for ENTSO-E and Daily Seasonal-Naive reproduce directly via `scripts/verify_frozen_benchmark.py`; the `N = 4,376` GBDT check requires running the frozen deterministic estimator in [`src/models/gbdt.py`](../src/models/gbdt.py). Substantive conclusions change by `< 0.1 MW`.)*

* **Information-Boundary Non-Equivalence:** Under Regulation (EU) No 543/2013 Art. 6.1.b, ENTSO-E `[6.1.B]` forecasts for delivery day $D$ are mandated for publication by `D-1 10:00 CET` (`14–38h` lead time), whereas rolling GBDT `h=24` always observes realized load up to `T - 24h` (newer information for late-day hours, older for early-morning hours). Regulatory deadlines reflect statutory EU rules rather than empirically timestamped submission receipts in the archived XMLs, and because this project includes **zero exogenous weather inputs**, performance gaps versus `[6.1.B]` should **not** be causally attributed to weather variables alone.

### B. Frozen UTC Calendar Implementation Limitation
While Gate 0.2 (`src/audit/timezone_dst.py`) documented converting UTC to `Europe/Stockholm` for local calendar features, the frozen helper `compute_target_calendar_features()` in [`src/features/calendar.py`](../src/features/calendar.py#L109-L137) derives all 6 calendar columns directly from **UTC timestamps** (`UTC+0`) rather than `Europe/Stockholm` (`CET`/`CEST`). Dynamically measured differences across both canonical timestamps and eligible modeling targets (`scripts/verify_frozen_benchmark.py`) are:

| Calendar Feature | Canonical `2022–2024` Grid ($N=26,304$) | Observed Core Actuals ($N=26,261$) | Eligible `2024 H2` `h=24` Targets ($N=4,385$) |
| :--- | :---: | :---: | :---: |
| `hour_of_day` | 26,304 (100.0%) | 26,261 (100.0%) | 4,385 (100.0%) |
| `day_of_week` | 1,740 (6.61%) | 1,738 (6.62%) | 300 (6.84%) |
| `day_of_month` | 1,740 (6.61%) | 1,738 (6.62%) | 300 (6.84%) |
| `month` | 57 (0.22%) | 57 (0.22%) | 9 (0.21%) |
| `is_weekend` | 497 (1.89%) | 497 (1.89%) | 85 (1.94%) |
| `is_public_holiday` | 101 (0.38%) | 101 (0.38%) | 5 (0.11%) |

Tree splits on `hour_of_day` alongside `month` can partially adapt to fixed seasonal offsets, but `hour_of_day` shifts by 1 hour across spring/autumn DST boundaries and `day_of_week` / `is_public_holiday` misclassify the `22:00–23:00 UTC` (`00:00–01:00` local) midnight hour. Because the benchmark implementation is frozen, [`src/features/calendar.py`](../src/features/calendar.py) was **not** modified, and modifying it is not claimed to necessarily improve forecasting accuracy without empirical retraining.
