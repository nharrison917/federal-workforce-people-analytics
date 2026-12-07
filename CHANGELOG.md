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
