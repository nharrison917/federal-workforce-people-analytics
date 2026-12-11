# Changelog

Project built with Claude Code (Anthropic) directing code and SQL, reviewed by Nick Harrison. See `docs/ai_use.md`.

## Stage 00: Scope and setup (2026-12-03)

- Repo scaffold, `.gitignore`, `.gitattributes`, `requirements.txt`, Python 3.13 `.venv`.
- `src/00_api_inventory.py`: lists all FWD file versions per dataset and writes `docs/reference/api_inventory/`.
- Person-identifier gate **passed** (none exists), so the segment-level rate design stands.
- Overturned plan constraint 2: data starts in 2005 (Employment monthly from 2011-06).
- Found 47% salary redaction, concentrated in Defense/DHS/DOJ.
- Recorded decisions D7-D14 in PLAN.md and findings in `docs/data_notes.md`.
- Decided time window Oct 2017 - Aug 2026 (D2) and redaction-aware scope (D1): government-wide for headcount and attrition, low-redaction agencies for pay and modeling.

## Stage 01: Download (2026-12-03)

- `src/01_download.py`: resolves current versions from the live listing, retries with backoff, ranged-GET fallback, atomic `.part` rename, pyarrow readability check, manifest with sha256 and row counts.
- Downloaded 322 files (Employment 2017-09..2026-08, Accessions and Separations 2017-10..2026-08): 7.8 GB, 0 failures, 0 retries, 564 s.
- Row totals: Employment 234.0M (2.02M-2.31M per month), Accessions 2.29M, Separations 2.27M.

## Stage 02: Profile (2026-12-07)

- `src/02_profile.py`: schema stability, null/blank/redacted shares, category frequencies, numeric ranges, redaction by agency, reporting lag, DRP flag. Covers all 234M Employment rows in ~90 s.
- `src/02b_version_drift.py`: row counts for all 1,277 file versions read from Parquet footers via HTTP range requests (a few MB instead of tens of GB).
- Findings: identical schema across all files; redaction limited to pay and geography; Separations occupational category missing from 2024-06 (recovered with a 99.4%-accurate lookup); files are by processing month with 1–24 month reporting lags; revisions remove 2–29% of 2025–26 event records; 2017–2023 data is frozen across versions.
- Decisions D15–D21 approved and recorded in PLAN.md.

## Stage 03: Warehouse (2026-12-07)

- `src/03_build_warehouse.py` runs `sql/03_01`–`03_04` into `data/interim/fwd.duckdb` (3.8 GB, ~160 s): raw views from the manifest, band and cleaning macros, data-derived lookups, and typed `emp`/`sep`/`acc` tables.
- Seed mappings in `sql/seeds/`. Added tenure-group and work-schedule dimensions.
- `tests/`: 81 pytest cases covering band edges, salary bounds, period boundaries, and seed mappings, run against the warehouse's own SQL macros.
- Row counts reconcile exactly with the manifest. D16 count corrected to 117 of 137 agency codes. DRP exits found inside quit and retirement codes.

## Stage 04: Validate (2026-12-08)

- `sql/04_01_flow_reconciliation.sql`: agency × month reconciliation of headcount against accessions and separations on effective, file-month, and month-end lag bases, with a mechanism classifier. Researched explanations live in `sql/seeds/reconciliation_annotations.csv`.
- `sql/04_02_integrity_checks.sql`: 20 checks in one `chk_results` table (11 Pass, 5 Info, 4 Flag, all explained), including a hash-based duplicate scan of all 234M Employment rows in ~45 s.
- `sql/04_03_definition_sensitivity.sql`: rates under D4 (transfers), D5 (DRP), and D18 (basis), government-wide and by agency.
- `src/04_validate.py` runs the stage in ~50 s and writes `reports/validation/` (CSVs, summary, two Plotly charts). `src/04b_external_reference.py` reproduces three figures published on data.opm.gov.
- `tests/test_reconciliation.py`: 18 tests running the real reconciliation SQL on synthetic data; added a `fiscal_year()` macro with tests (104 tests total).
- Findings: 83% of large agency-month gaps traced to a mechanism, led by month-end effective dates; June 2026 duplicate submission (corrects a Stage 02 note); OPM headcount matches exactly; transfers out outnumber transfers in 1.62:1; excluding transfers reorders agency attrition rankings (rank correlation 0.79).
- `docs/validation_log.md` written. Decisions D22 (June 2026 dedup) and D23 (symmetric federal-wide definition) approved 2026-12-11. External check E4 done: Table Builder matches headcount exactly and monthly events within 0.32%.

## Stage 05: Aggregate for Power BI (2026-12-11)

- `sql/05_01_fact_tables.sql`: three fact tables and nine dimensions at month grain; D22 duplicate removal applied by subtraction from the raw duplicate rows; salary restricted to the D16 pay population at build time.
- `sql/05_02_fact_checks.sql`: 9 checks prove the facts reproduce the warehouse and Stage 04 exactly (all pass), plus an event-file duplicate check (cohort and redaction effects, no action needed).
- `src/05_aggregate.py` builds and exports 12 Parquet files to `data/processed/` (38.6 MB) in ~30 s and writes 23 KPI reference values for the Stage 07 measure hand-checks.
- New rule macros `appointment_type()` and `occ_cat_clean()` with tests (118 tests total). New seed `sql/seeds/duplicate_submissions.csv`.
- `docs/kpi_definitions.md`: every KPI's definition, competing definitions reconciled with Stage 04 evidence, and reference values.
- Decisions D24 (appointment-type grain) and D25 (no suppression in tables; rates hidden below an average headcount of 30 in the report) recorded.

## Stage 06: Model (2026-12-11)

- `src/06_model.py`: negative binomial (NB2) models of segment separation rates with a person-years offset, agency and fiscal-year controls, and agency-clustered CIs, for voluntary and federal-wide separations, Baseline and Reshaping. Also a single-year tenure curve and a descriptive leaver-vs-workforce pay gap. Runs in ~160 s and writes `data/processed/model_*.csv`, `reports/model/` (four Plotly charts, three README PNGs, summary), and `models/` (JSON metadata committed; pickles gitignored).
- Findings: first-year staff, under-30s, over-60s, senior executives, and term appointments leave at 2–5× the reference rates. Retirements step up at 20 and 30 years of service. In the Reshaping period, exits ran 2.1× what Baseline patterns predict (1.3× excluding DRP), concentrated in administrative, professional, and clerical work, and higher grades lost their usual stability. Within grade, occupation, and tenure, voluntary leavers earn ~$2,200 less than the people who stay.
- **Found and fixed a cross-stage data issue (D26).** OPM re-coded occupational categories in Oct 2024 and Mar–Apr 2025, and the D21 lookup carried the old coding into separations while headcount used the new one, so FY2025+ clerical separation rates looked roughly halved. `occ_cat_code` in all warehouse tables now uses the current coding, with OPM's value kept as `occ_cat_reported`. New checks I17–I18 and 7 tests (125 total). Stages 03–06 rebuilt: totals, Stage 04 results, and Stage 05 KPI reference values unchanged.
- Documented separations with blank pay plan and grade from 2024 (up to 2.9% a year). Stage 04/05 CSV exports are now sorted, so reruns produce no spurious diffs. Corrected the Stage 04 check tally (it was 9 Pass, 7 Info, not 11 Pass, 5 Info).
- `docs/model_notes.md`: design, diagnostics, results, modeling choices, and 10 limitations. Decision D26 recorded in PLAN.md. JOLTS benchmark (optional) not done.
