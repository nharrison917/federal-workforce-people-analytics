# Data Notes

Source: OPM Federal Workforce Data (FWD), https://data.opm.gov. Data dictionary: `docs/reference/FWD Data Dictionary.xlsx`.

## Stage 00: API inventory and constraint checks (2026-12-03)

Script: `src/00_api_inventory.py`. Output: `docs/reference/api_inventory/` (raw JSON listings and `inventory.csv`).

### Coverage

| Dataset | Months listed | First | Last | Notes |
|---|---|---|---|---|
| Employment | 210 | 2005-03 | 2026-10 | Quarterly (Mar/Jun/Sep/Dec) until 2011; **continuous monthly from 2011-06** |
| Accessions | 262 | 2005-01 | 2026-10 | Continuous monthly |
| Separations | 262 | 2005-01 | 2026-10 | Continuous monthly |

- Every month has exactly one `current: true` version. Superseded versions remain listed (`current: false`). The highest version seen is 5. Recent revisions republished 2024 files in Oct 2026, so the downloader must always resolve the *current* version from the listing instead of assuming `version=1`.
- **Plan constraint 2 was wrong:** record-level data starts in 2005, not late 2023. That opens a much longer pre-2025 Baseline period. See the open decision on the time window.

### Download mechanics

- `GET /api/v1/files/employment/2026/08/1/download` returned the full 57.3 MB file (HTTP 200, ~2 s). The documented 25 MB response limit didn't bite.
- The server supports HTTP byte ranges (`206 Partial Content`, `Content-Range: bytes 0-1023/57303307`). The downloader falls back to ranged chunks if a full GET fails.
- Files are served as `application/vnd.apache.parquet`, with a filename like `employment_202608_1.parquet`.

### Constraint 1: person identifier (GATE)

**Passed: no person identifier exists** in Employment, Accessions, or Separations (Aug 2026 files checked). Records can't be linked across months or files, so attrition stays a segment-level rate (separations / average headcount) and there's no survival or Cox model.

Note: `service_computation_date_leave` (an exact date) plus agency, series, grade, and duty station could in principle support probabilistic record linkage. We deliberately won't attempt it. It would be fragile, it's ethically questionable on a PII-scrubbed public release, and it isn't needed for a workforce report.

### Schema (Aug 2026 Employment: 2,024,832 rows, 64 columns)

- **All columns are stored as strings**, including pay, length of service, and dates. Stage 03 must cast explicitly (`TRY_CAST`) and count failures.
- `count` is `1` on every row (one row = one person). Headcount = row count = `SUM(count)`.
- Key fields: `agency`, `agency_subelement`, `department`, `occupational_category`, `occupational_series`, `grade`, `pay_plan`, `length_of_service_years` (exact, one decimal), `age_bracket` (5-year bands, from LESS THAN 20 to 65 OR MORE), `annualized_adjusted_basic_pay`, `supervisory_status`, `stem_occupation`, `education_level`, `veteran_indicator`, `work_schedule`, duty-station geography, `snapshot_yyyymm`.
- **Accessions** add `accession_category(_code)`, `pathways_group`, `appointment_not_to_exceed_date`, `personnel_action_effective_date_yyyymm`.
- **Separations** add `separation_category(_code)`, `drp_indicator` (Deferred Resignation Program flag), `pathways_group`, `appointment_not_to_exceed_date`, `personnel_action_effective_date_yyyymm`.
- Separation categories come pre-mapped by OPM. Aug 2026 counts: Quit 5,536; Retirement - Voluntary 2,803; Termination (expired appt/other) 1,854; Transfer out - individual 848; Other separation 823; Retirement - other 268; RIF 74; Retirement - early out 48; Transfer out - mass transfer 16. Stage 03 rolls these up instead of decoding raw nature-of-action codes.

### Constraint 5: redaction (first look, Aug 2026)

| Scope | Salary `REDACTED` |
|---|---|
| All rows | **47.4%** (960,796 of 2,024,832) |
| Dept of the Navy / Army / Air Force / Defense | 100% |
| Homeland Security | 76.6% |
| Justice | 66.3% |
| Treasury | 17.4% |
| Other large agencies (VA, USDA, HHS, SSA, etc.) | ~0.4–4% |
| Excluding Defense | 20.7% |

About 956K rows also have grade, occupational series, or duty-station state redacted, very likely the same Defense rows. Stage 02 will confirm field by field. **Redaction isn't random:** it follows national-security and law-enforcement roles, so analyses of pay (and possibly grade and occupation) on non-redacted rows describe a non-representative subset. That needs a scope decision.

### Constraint 6: field names

Resolved: the actual schema is listed above. It's not the legacy FedScope names (AGY, LOSLVL, PATCO, ...).

### Not yet checked (Stage 02)

- Whether schema, categories, and redaction are stable back to 2005/2011.
- Constraint 3 (admin-leave timing during 2025) and constraint 4 (Sep 2026 DoW processing change, Oct 2026 USDA payroll gap) in the data itself.

## Stage 01: download results (2026-12-03)

Manifest: `data/raw/manifest.csv` (gitignored with the data; regenerate with `python src/01_download.py`).

| Dataset | Files | Window | Size | Rows per month | Total rows |
|---|---|---|---|---|---|
| Employment | 108 | 2017-09 to 2026-08 | 7.59 GB | 2.02M – 2.31M | 234.0M |
| Accessions | 107 | 2017-10 to 2026-08 | 0.08 GB | 4,862 – 45,000 | 2.29M |
| Separations | 107 | 2017-10 to 2026-08 | 0.09 GB | 12,270 – 120,540 | 2.27M |

First sanity read (row counts only, to be confirmed in Stage 02/04):
- Sep-snapshot headcount rises from 2.09M (2017) to a peak of 2.31M (2024), then falls to 2.19M (Sep 2025) and 2.02M (Aug 2026).
- Separations peak at **120,540 in Sep 2025**, about 3.5x the next-highest month. That's consistent with Deferred Resignation Program exits taking effect on Sep 30, 2025 (constraint 3). `drp_indicator` will confirm.
- Accessions bottom out at **4,862 in Mar 2025**, consistent with the 2025 hiring freeze. Summer peaks (Jul 2022: 45,000) reflect seasonal hiring.
- **Possible recent-month undercount:** Aug 2026 has the fewest separations in the window (12,270). Recent months are revised upward in later versions (versions up to 5 exist) as late personnel actions are processed. Stage 02 should compare first and current versions of revised months to measure how much recent months grow, and decide whether to flag the last 2–3 months as provisional.
