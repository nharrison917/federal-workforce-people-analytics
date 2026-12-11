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

## Stage 02: profile (2026-12-07)

Scripts: `src/02_profile.py` (sections A–G), `src/02b_version_drift.py` (section H). Outputs: `reports/profile/*.csv`. The full profile of 234M Employment rows runs in about 90 s in DuckDB.

### A/G. Schema and snapshot integrity: clean
- All 322 files have identical schemas (Employment 64 columns, Accessions 68, Separations 69). Every column is stored as a string.
- Every Employment row's `snapshot_yyyymm` equals its file month.

### B/E. Redaction is record-level and covers pay and geography only
Redacted fields move together on the same ~47% of Employment rows: salary, every duty-station and locality field, bargaining unit, and personnel office ID. **Grade, occupational series and category, length of service, and age are not redacted** (the only exception is Energy, where grade is redacted on 15.3% of rows).

Consequence: the Stage 06 rate model's predictors are available for the whole government. The pay restriction (D1) is still needed for salary analysis, but **not** for the rate model.

Salary redaction by agency (all years): Army, Navy, Air Force, and DoD 100%; DHS 73.4%; DOJ 65.2%; Energy 17.6%; Treasury 17.4%; NRC ~12%; Labor 9.2%; most others below 5%. Rates are stable year to year, with one exception: OPM fell from ~43% to ~1.4% in 2020, apparently a policy change.

| Salary-redaction threshold | Agencies kept | Share of employee-months | Residual redaction inside kept agencies |
|---|---|---|---|
| < 5% | 123 of 143 | 43.9% | 1.49% |
| < 10% | 127 of 143 | 44.6% | 1.61% |

### Separations: occupational category missing from June 2024
`occupational_category` in Separations is `NO DATA REPORTED` or null on **81–87% of records from file month 2024-06 onward** (0% before). Accessions and Employment are unaffected. It appears to be an upstream processing change.

**Recovery:** build a lookup from Employment of (occupational_series_code, pay_plan_code, grade) to the majority occupational_category_code. Series alone isn't enough, because PATCO category depends on grade for some series (for example 0303 is Clerical at low grades and Technical at higher ones). Backtest on Separations records whose category *is* known: **99.43% agreement** (1,729,200 of 1,739,074). The lookup recovers 96.8% of missing records (515,708 of 532,522). The rest get `Unknown`. This becomes a Stage 03 derived field and a Stage 04 validation-log entry.

### C. Category sentinels
Values that mean "unknown" vary by field: `UNSPECIFIED` (age), `NO DATA REPORTED`, `INVALID` and `*` (occupational category code), and `INVALID` (pay basis, tenure, work schedule). Stage 03 maps all of them to `Unknown`. Grade and pay plan have many codes that appear in only some years, which is expected as plans are created and retired. Grade bands are built from pay plan plus grade.

### D. Numeric fields
- No cast failures in pay, length of service, or service computation date.
- Length of service: 0–81 years, none negative. 7,184 employee-months exceed 60 years: plausible but rare, flagged in Stage 04 integrity checks and not nulled.
- **Salary top end:** values cluster up to ~$550k in legitimate high-pay plans (VA physicians `VM`, DoD physicians `GP`, `RF`, `AD`, `SR`). **No values fall between $550k and $1M.** The 29 rows above $1M (up to $327M, mostly hourly wage plans `WG`/`WS`) are clearly errors.
- **Salary low end:** 9,253 rows have pay basis `WITHOUT COMPENSATION`. Among `PER ANNUM` rows: 1,027 at $0, 304 at $1–999, 3,353 at $1k–10k, and 4,897 at $10k–15k. The lowest GS step (GS-1 step 1 with locality) is above ~$20k across the window.
- GS median pay rises from $75.9k (2017) to $100.6k (2026).

### F. Reporting lag: files are by processing month, not effective month
- 93.7% of Separations and 97.3% of Accessions records are effective in their file month. The rest are late-reported actions from up to 24 months earlier (none from the future).
- For effective months in 2018–2024, the share of separations reported within k months is: k=0 95.9%, k=1 97.8%, k=2 98.4%, k=3 98.8%, k=6 99.3%. For accessions: k=0 98.2%, k=1 99.2%, k=6 99.5%.
- **Consequence:** counting by effective month is more accurate, but the latest months are understated by about 1–4% until later files arrive. Our files end at Aug 2026, so effective months Jun–Aug 2026 are provisional.

### F. DRP flag
`drp_indicator = Y` first appears in Jan 2025 (6 records), grows through summer 2025, and peaks at **96,177 in Sep 2025** (80% of that month's separations). A second wave follows in Dec 2025 (15,405) and Jan 2026 (13,507), then tapers: Mar 2026 2,503, Apr 507, and from May 2026 onward under 1% of separations.

### H. Version drift: revisions remove records (2026-12-07)
Row counts for all 1,277 versions (current and superseded) of every file in the window were read from Parquet footers via HTTP range requests (`src/02b_version_drift.py`). Change from v1 to current version:

| Data year | Employment | Separations (median / worst) | Accessions (median / worst) |
|---|---|---|---|
| 2017–2022 | 0% | 0% | 0% |
| 2023 | 0% | 0% / -0.01% | 0% / -0.07% |
| 2024 | 0% | -0.08% / -0.17% | -0.61% / -1.62% |
| 2025 | 0% | -2.3% / -16.1% (Oct) | -7.6% / -29.3% (Oct) |
| 2026 | 0% (Jun 2026 +4.2%) | -2.6% / -13.3% (Feb) | -6.3% / -21.7% (Feb) |

- **The hypothesis in the Stage 01 notes was wrong.** Revisions *shrink* recent Accessions and Separations files instead of filling them in. The most likely explanation is cancelled or corrected personnel actions being removed. It's unconfirmed, and the October 2025 peak coincides with the Oct–Nov 2025 shutdown and agency reorganizations.
- Late-reported actions don't show up as revisions. They arrive in **later months' files** (section F). The two effects pull in opposite directions for unrevised months: late reports are still missing (undercount) and records that later get cancelled haven't been removed yet (overcount).
- Employment snapshots don't change across versions, except June 2026, where v1 was ~4% short (likely a missing agency payroll submission, similar to OPM's flagged Oct 2026 USDA gap). **Corrected in Stage 04:** the current version (v3) over-corrects and repeats ~13K records in four DoD and Army sub-agencies.
- Baseline-period data (2017–2023) is effectively frozen. All revision activity is in 2024 onward.
- **Consequence:** always use current versions (the downloader does). Treat the latest months (Jun–Aug 2026, including the unrevised v1 for Aug 2026) as provisional. Version differences are a candidate explanation for gaps against OPM's published dashboard figures in Stage 04.

### Decisions from Stage 02 (approved 2026-12-07)
Recorded in `PLAN.md` section 3. Each maps to its evidence above:

| Decision | Evidence section |
|---|---|
| D15 salary bounds < $15k or > $600k nulled | D. Numeric fields |
| D16 pay population: agencies with < 5% salary redaction | B/E. Redaction |
| D17 rate model government-wide | B/E. Redaction (predictors unredacted) |
| D18 effective-month attribution; Jun–Aug 2026 provisional | F. Reporting lag; H. Version drift |
| D19 periods: Baseline Oct 2017–Dec 2024, Reshaping Jan 2025–Apr 2026, After May–Aug 2026 | F. DRP flag |
| D20 fiscal-year fixed effects in the rate model | Baseline spans COVID and the 2022–23 quit wave |
| D21 separations occupational category recovered via lookup | Separations: occupational category missing |

## Stage 03: warehouse (2026-12-07)

Build: `python src/03_build_warehouse.py` runs `sql/03_01` to `03_04` into `data/interim/fwd.duckdb` (3.8 GB, about 160 s). Summary: `reports/warehouse/build_summary.txt`. Rule tests: `pytest` (81 tests, < 1 s).

**Design choices**
- **Materialized tables, not views.** The raw Parquet is all-string and 7.6 GB, so `emp`, `sep`, and `acc` are built once as typed, slim tables (18–27 columns) for the repeated queries in Stages 04–06.
- **Rules as SQL macros** (`03_02_bands_and_mappings.sql`: `los_band`, `grade_band`, `age_band`, `salary_clean`, `period_of`, ...). That file has no data dependency, so `tests/` loads it into an empty in-memory database and tests every edge case against the exact SQL the warehouse uses.
- **Mappings as seed CSVs** in `sql/seeds/`: separation code to group, voluntary, and transfer flags; accession code to group and new-hire flag.
- **Data-derived lookups** in `03_03_lookups.sql`: the D21 occupational-category lookup, the D16 pay-population agency list, and `ref_agency` (latest name per agency and sub-agency code).
- **Two dimensions added beyond the plan:** `tenure_group` (career, career-conditional, term, temporary) and `schedule_group` (full-time, part-time, seasonal, intermittent). Expired-appointment terminations are concentrated in temporary and seasonal staff, so attrition comparisons need to be able to separate them.

**Build results**
- Row counts match the manifest exactly for all three tables (Employment 233,990,186; Separations 2,272,884; Accessions 2,293,233).
- Unknown shares in Employment are all under 0.1% (occupational category 0.064%, tenure 0.019%, grade band 0.015%).
- **Grade bands (Aug 2026):** GS 09-12 29.5%, Other pay plan 25.8%, GS 13-15 21.5%, GS 01-08 15.5%, Federal Wage System 7.3%, Senior 0.4%. "Other pay plan" (nursing, TSA, FAA, demonstration projects, ...) is large because those grades aren't comparable with GS.
- **Salary statuses (D15):** OK 123.4M, Redacted 110.0M, Missing 0.5M, Below floor 21,601, Above ceiling 29, matching Stage 02 exactly.
- **Pay population (D16):** 117 of 137 agency codes, 43.9% of employee-months, 1.49% residual redaction. The excluded 20 agencies are 82.7% redacted.
- **D21 imputation:** separations with an imputed occupational category are 115K (2024), 303K (2025), and 97K (2026). Unknown remains 1–3% per year. *Since Stage 06, D21 is only the fallback: D26 assigns the current coding to every row.*
- **Events effective before Oct 2017** (late-reported in window files): 2,709 separations and 573 accessions, kept in the tables with `in_window = false` and excluded from facts.
- **DRP exits are coded as ordinary separation categories:** 67,904 quits, 53,230 voluntary retirements, and 18,253 early-out or other retirements carry `drp_indicator = Y`. **Voluntary attrition (D5) therefore includes DRP exits during Reshaping.** A "voluntary excluding DRP" measure is planned so the underlying quit and retirement rate stays visible.

## Stage 04: validation (2026-12-08)

Full results, methods, and status for every check are in `docs/validation_log.md`. Outputs are in `reports/validation/`. Facts that change how the data should be read:

- **Headcount and flows reconcile closely in normal months.** The government-wide mean monthly gap is 0.17% of headcount in Baseline. Over the whole window, headcount falls 85K more than recorded flows explain (3.8% of separations).
- **Month-end effective dates are the largest source of gaps.** Someone separating on the last day of a month (Dec 31 retirements, Sep 30 DRP exits) is still in that month's end-of-month snapshot. Counting separations by effective month (D18) therefore puts the separation one month before the headcount drop. The Sep 2025 DRP wave shows as +92K then −81K gaps.
- **Not every headcount change is a personnel action:** school-year and seasonal staff move in and out of non-pay status (DoD Education Activity, IRS, Forest Service, Park Service), cancelled actions disappear from later file versions (Feb–Mar 2025), and one reorganization was recorded on one side only (Army Medical Command → DoD, Jul–Sep 2022).
- **Reporting artifacts exist in the snapshots:** partial submissions (HHS Oct–Dec 2020, DoD Sep 2025), 16 small-agency missing months (mostly Apr 2025), and a **duplicate submission in June 2026** (~13K excess rows in DD34, DD01, DD06, ARXF). Fixed in Stage 05 (D22).
- **Exact-duplicate rows are normal in redacted agencies** (3.2% of employee-months), because redaction blanks the fields that tell people apart. Duplicate detection must look for one-month spikes, not duplicates as such.
- **Transfers don't pair up:** 1.62 transfers out per transfer in, probably transfers to employers outside FWD coverage. Federal-wide rates exclude transfers on both sides (D23).
- **OPM's published figures:** headcount matches our row count exactly (Oct 2026 headline and three Table Builder months). Table Builder counts separations and accessions by effective date (supports D18) and agrees with ours within 0.32%; the remainder is late reports in Sep/Oct 2026 files. OPM's "−259,397 since January 20, 2025" is a net-flow figure. The snapshot decline over the same period is ~284K.

## Stage 05: Power BI tables (2026-12-11)

Build: `python src/05_aggregate.py` (~30 s; needs the Stage 03 warehouse and Stage 04 tables). Output: 12 Parquet files in `data/processed/` (39.8 MB after D26; 38.6 MB as first built). Definitions: `docs/kpi_definitions.md`. Checks: `docs/validation_log.md`, Stage 05.

**Star schema**

| Table | Rows | Grain / content |
|---|---|---|
| `fact_headcount` | 10.2M | month × sub-agency × occupational category × grade band × length-of-service band × age band × appointment type → headcount, salary_sum, salary_n |
| `fact_separations` | 1.1M | the same keys × separation category × DRP flag → separations, salary_sum, salary_n |
| `fact_accessions` | 0.8M | the same keys × accession category → accessions, salary_sum, salary_n |
| `dim_date` | 108 | month, calendar and fiscal year, fiscal month, period, provisional and lead-in flags |
| `dim_agency` | 601 | sub-agency (key) → agency, department, names, pay-population flag |
| 7 small dimensions | 4–8 each | occupational category, grade band, length-of-service band, age band, appointment type, separation category (voluntary / transfer / retirement / federal-wide flags), accession category (new hire / transfer in / federal-wide flags) |

**Design choices**
- **Grain (D24).** The plan's grain plus one *appointment type* attribute (Permanent / Term or temporary / Seasonal or intermittent). It collapses tenure group and work schedule, so attrition can be reported for the permanent workforce. Expired-appointment terminations (472K) are concentrated in temporary and seasonal staff. Adding both fields separately would have taken the headcount table from 25 MB to 44 MB; the combined attribute costs 7 MB.
- **One-column agency key.** Sub-agency codes are unique across agencies (599 codes = 599 pairs), so facts carry `agency_subelement_code` alone and `dim_agency` supplies the agency. Two sub-agency codes appear only in event files (42 rows), so `dim_agency` is built from all three tables.
- **Salary is restricted when the tables are built.** `salary_sum` and `salary_n` cover the D16 pay population only, so no report measure can average in a heavily redacted agency.
- **Category flags live on the dimensions.** Voluntary, transfer, retirement, and new-hire flags are fully determined by the category, so they sit on the category dimensions and the facts stay narrow.
- **D22 is applied without changing the warehouse.** The duplicate copies are identified in the raw rows (the same whole-row hash as Stage 04), converted to fact keys with the same rule macros, and subtracted from the aggregated cells. Stage 03–04 outputs stay exactly as validated.
- **No small-cell suppression in the tables (D25).** The source is public at record level, and suppression would break totals. Small groups are handled in the report: rates are blank when average headcount is under 30.

## Stage 06: model (2026-12-11)

Method, results, and limitations: `docs/model_notes.md`. Two data findings from this stage change how the data should be read:

- **OPM re-coded occupational categories twice (D26).** In Oct 2024, about 690 (series, pay plan, grade) combinations moved between categories, mostly Technical → Clerical (Clerical +140,690 and Technical −139,345 in one month). In Mar–Apr 2025, series 1101 moved Administrative → Clerical. Nobody changed jobs; only the labels changed. Combined with the D21 lookup, which carried the old coding into separations, this made FY2025+ clerical separation rates look roughly halved. **All tables now use the current OPM coding in every month** (`occ_cat_code`). OPM's value as filed is kept in `occ_cat_reported`, and `occ_cat_source` records which rule applied. Consequence: occupation figures for 2017–2024 won't match occupation tables OPM published at the time. Evidence: `docs/validation_log.md`, Stage 06.
- **Separations with blank pay plan and grade from 2024:** 0.93% (2024), 2.89% (2025), 1.32% (2026), vs. ~0.01% before. They show as grade band Unknown in counts and are dropped from rate models, which need a matching headcount cell.
