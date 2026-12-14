# PLAN.md — Federal Workforce People Analytics (OPM)

Working title: **Federal Workforce People Analytics** (rename freely)
Owner: Nick Harrison · Created: 2026-12-03 · Status: Stage 06 complete; Stage 07 next

## 1. Purpose

Build a People Analytics workforce report on real, public, record-level federal HR data:
headcount, attrition, hiring, and pay, with defined KPIs, a documented validation trail,
statistical modeling in Python, and a multi-page Power BI report.

Target keywords from current postings (Gartner BI Analyst, Gartner People Analytics,
Aon Compensation, EquipmentShare People Data Analyst):

| Keyword | How this project shows it |
|---|---|
| Data validation and accuracy (4/4 postings) | Stage 04 reconciliation checks and `docs/validation_log.md` |
| Excel / Power Query (3/4) | Power Query transforms in Power BI (same engine as Excel) |
| Executive-ready outputs (3/4) | One-page executive summary and PDF export |
| Power BI (2/4, required) | PBIP project with DAX measures and 4–5 report pages |
| SQL (2/4) | DuckDB SQL files for the warehouse and reconciliation |
| Python (2/4) | Download, profiling, and GLM rate modeling |
| KPI definition (2/4) | `docs/kpi_definitions.md` with competing definitions reconciled |
| Statistical testing (1/4) | Poisson / negative binomial rate ratios with confidence intervals |
| Responsible AI use (Gartner BI) | `docs/ai_use.md`: what AI did, what Nick verified |

## 2. Data source

**OPM Federal Workforce Data (FWD)** — https://data.opm.gov

- **Employment:** monthly snapshot of active employees in pay status on the last day of the month (EHRI Status). Over 2M rows per month.
- **Accessions:** personnel actions for people entering federal civilian employment (new hires, transfers in) (EHRI Dynamics).
- **Separations:** personnel actions for people leaving (quits, retirements, transfers out, RIFs, other) (EHRI Dynamics).
- **API:** `https://data.opm.gov/api/v1/files/{dataset}` lists files (JSON); `https://data.opm.gov/api/v1/files/{dataset}/{year}/{month}/{version}/download` returns Parquet. No authentication. 25 MB response limit and rate limiting (HTTP 429), so download politely with retries.
- **Monthly file sizes:** Employment 26–75 MiB, Accessions up to ~1 MiB, Separations up to ~4 MiB.
- **Data dictionary:** "FWD Data Dictionary.xlsx", linked from the Data Downloads page. Download it manually in Stage 00 and save it to `docs/reference/`.
- **Benchmark (optional):** BLS JOLTS quits and separations rates for federal government and total private industry.

> **Stage 00 findings (2026-12-03), detailed in `docs/data_notes.md`:** no person identifier in any file (gate passed). Coverage starts in 2005, not late 2023 (Employment is monthly from 2011-06). Full downloads of 57 MB files work (HTTP 200), and the server supports byte ranges, so the 25 MB limit isn't binding. Salary is redacted on 47% of Employment rows (100% for Defense, 77% DHS, 66% DOJ). Separation and accession categories come pre-mapped. `drp_indicator` flags Deferred Resignation Program separations.

### Known data constraints (verify in Stage 00–02)

1. **No person identifier.** OPM says the files contain no PII. Assume records can't be linked across months or across files, so **no individual-level survival or Cox model**. Attrition is measured as segment-level rates: separations ÷ average headcount for the same segment and period. Confirm against the dictionary. If a pseudonymous ID does exist, revisit.
2. **Coverage start.** Record-level FWD files appear to begin around late 2023 (one public project used Dec 2023 – Jul 2026). Confirm the earliest month from the API list endpoint.
3. **2025 workforce reshaping.** Deferred resignations and reductions in 2025 create a large shock. Earlier OPM notes say employees on administrative leave pending resignation or retirement were counted as current employees, which delays when separations show up. Treat this as a labeled period, not noise.
4. **Recent-month issues.** OPM flags September 2026 Status and Dynamics data as affected by a Department of War processing change, and the October 2026 Department of Agriculture payroll file as missing. Default: end the analysis window at **August 2026**.
5. **Redaction.** Some fields are redacted for sensitive records. Quantify how many in Stage 02.
6. **Field names are unconfirmed.** Don't hard-code columns until Stage 02 profiles the actual Parquet schema. Legacy FedScope used names like AGY, AGYSUB, SEP (separation code), LOS / LOSLVL (length of service), PATCO (occupation category), plus grade, pay plan, salary, age band, and location. The new files may differ.

### Prior art (don't copy; differentiate)

`github.com/gbarakat/Federal-Workforce-Shock` uses the same OPM files (DuckDB, aggregated fact tables) to study the 2025 deferred-resignation shock. **This project's angle is different:** a People Analytics team's recurring workforce report, with KPI governance, a validation trail, recruiting and pay views, and a Power BI deliverable. The shock is context, not the headline.

## 3. Open decisions (defaults chosen; change in Stage 00 if needed)

| # | Decision | Default |
|---|---|---|
| D1 | Scope | Government-wide, with agency and sub-agency slicers. Optional one-agency deep dive later. |
| D2 | Time window | First available month through Aug 2026 |
| D3 | Period handling | Add a `period` dimension: Baseline (pre-2025 reshaping) / Reshaping (2025) / After. Fit models on Baseline; compare as a sensitivity check. |
| D4 | Separation rate definition | Two versions: **Federal-wide** excludes transfers out (the person stays in federal service). **Agency-level** includes transfers out (the agency loses the person). Document both. |
| D5 | Voluntary attrition | Quits + voluntary retirements. Excludes RIF, termination, death, transfers. Confirm codes against the dictionary. |
| D6 | SQL engine | **DuckDB**: reads Parquet directly and handles tens of millions of rows. SQLite would struggle at this size. It's standard SQL either way. |

### Decided 2026-12-03

| # | Decision | Outcome |
|---|---|---|
| D7 | Target-role emphasis | Lean toward **People Analytics and Aon Compensation** roles: KPI governance, statistical modeling, and pay analysis get the extra polish. Power BI is still a full deliverable. |
| D8 | Timeline | About a week, scope not cut yet. Watch where progress stalls, then decide on the optional pieces. |
| D9 | Power BI learning approach | Nick builds the first pages and core measures by hand while Claude explains each step. The Modeling MCP server comes in later for repetitive measures. A "Power BI from zero" primer (`docs/powerbi_primer.md`) is written before Stage 07. |
| D10 | Charts | Plotly HTML for analysis charts. PNG export (kaleido) for the 2–3 that go in the README and PDF. |
| D11 | Stakeholder output | Executive summary as a **PDF**. |
| D12 | Salary bounds | Profile the distribution in Stage 02 first, then propose a floor and ceiling anchored to the GS pay table and the SES cap for Nick's approval before nulling anything. |
| D13 | Repo | GitHub `nharrison917/federal-workforce-people-analytics` (public). Local folder keeps its underscore name. Python 3.13 `.venv`. |
| D1 (revised) | Scope and redaction | Headcount and attrition: government-wide, Defense included; redacted grade, occupation, or location values become an explicit "Redacted" category, not dropped. Pay analysis and the Stage 06 rate model: restricted to agencies with < ~5% salary redaction (expected to exclude Defense, DHS, DOJ, likely Treasury). Exact list set from Stage 02 profiling and stated as a scope limit on the Data Notes page. **Why:** redaction follows national-security and law-enforcement roles, so dropping redacted rows would bias pay results. *Agency list set by D16. Rate-model scope superseded by D17.* |
| D2 (revised) | Time window | **Oct 2017 (FY2018 start) through Aug 2026.** Sep 2017 Employment is also pulled so Oct 2017 has a prior month for average headcount and flow reconciliation. Baseline = FY2018–FY2024 (pre-COVID, COVID, 2022–23 quit wave). *Period boundaries refined by D19.* |
| D14 | Train/test split | Not used. Stage 06 is inferential (rate ratios with CIs), not predictive. Period-based comparison (Baseline vs. Reshaping) serves as the out-of-sample check. |

### Decided 2026-12-07 (from Stage 02 profiling; evidence in `docs/data_notes.md`, Stage 02 sections)

| # | Decision | Outcome | Evidence |
|---|---|---|---|
| D15 (P1) | Salary bounds (resolves D12) | Null `annualized_adjusted_basic_pay` when < $15,000 or > $600,000. About 21.6K of 123.4M non-redacted employee-months (0.02%). Nulled counts are logged in `validation_log.md`. | Section D: no GS pay below ~$20k. Values under $15k are mostly `WITHOUT COMPENSATION`, $0, and `INVALID` pay basis. No values between $550k and $1M. The 29 values above $1M (up to $327M) are errors. |
| D16 (P2) | Pay-analysis population | Agencies with < 5% salary redaction (all-years average): 117 of 137 agency codes, 43.9% of employee-months (corrected from "123 of 143" in Stage 03: the profile counted code-name pairs, and some agencies were renamed). Residual redaction inside them is 1.49%; those rows are excluded from salary measures. | Sections B/E: a 10% threshold adds only 0.7 points of coverage. Redaction rates are stable by year except OPM (dropped from ~43% to ~1% in 2020). |
| D17 (P3) | Rate-model scope (revises D1) | Stage 06 rate model is **government-wide**, Defense included. Only salary analyses use the D16 population. | Section B/E: redaction covers pay, geography, bargaining unit, and personnel office only. Grade, occupation, length of service, and age are unredacted (Energy grade 15% is the one exception). |
| D18 (P4) | Event-month attribution | Separations and accessions are counted by **effective month** (`personnel_action_effective_date_yyyymm`), not file month. **Jun–Aug 2026 are labeled provisional.** Stage 04 compares effective-month and file-month bases. | Section F: 93.7% of separations are effective in their file month; 98.4% are reported within 2 months. Section H: revisions remove 2–29% of 2025–26 records, so unrevised months may move in both directions. |
| D19 (P5) | Period boundaries (refines D3) | **Baseline** Oct 2017 – Dec 2024. **Reshaping** Jan 2025 – Apr 2026. **After** May – Aug 2026 (provisional). | Section F: the first `drp_indicator = Y` appears in Jan 2025. DRP stays above 1% of separations through Apr 2026 and falls below 1% from May 2026. |
| D20 | Year controls in the rate model | Include fiscal-year fixed effects in the Stage 06 model instead of treating the Baseline as one flat period. | The Baseline spans pre-COVID, COVID (2020–21), and the 2022–23 quit wave, which shift rates for reasons unrelated to segment. Without year controls, segment rate ratios would absorb those shifts. |
| D21 | Separations occupational category | Recover the missing category (from 2024-06) with an Employment-derived lookup: (series, pay plan, grade) to majority category. The remainder becomes `Unknown`. *Now the fallback under D26, which applies the current coding to every row.* | Section "Separations: occupational category missing": backtest agreement is 99.43% on known records, and the lookup recovers 96.8% of missing ones. |

### Decided 2026-12-11 (from Stage 04 validation; evidence in `docs/validation_log.md`)

| # | Decision | Outcome | Evidence |
|---|---|---|---|
| D22 | Duplicate submissions | In Stage 05, keep one copy of each exact-duplicate Employment row in the five spike sub-agency-months only: DD34, DD01, DD06, ARXF (Jun 2026) and DD15 (May 2026). Removes 13,843 rows; the count is logged. Duplicates elsewhere stay. | Check I03: one-month spikes against a rolling 7-month median. Background duplicates (3.2% of rows) are distinct people with identical redacted profiles. About 165 of the removed rows are background copies (1.2%). |
| D23 | Federal-wide hires (extends D4) | The federal-wide view excludes transfers in from hires, as it excludes transfers out from separations. The agency view includes both. | Check 4 and I16: transfers out outnumber transfers in 1.62:1, so mixing definitions makes federal-wide hire and separation rates inconsistent. |

### Decided 2026-12-11 (Stage 05 build; evidence in `docs/data_notes.md`, Stage 05)

| # | Decision | Outcome | Evidence |
|---|---|---|---|
| D24 | Fact grain | Plan grain (month × sub-agency × occupational category × grade band × length-of-service band × age band) plus one `appointment_type` attribute collapsing tenure group and work schedule: Permanent / Term or temporary / Seasonal or intermittent / Unknown. | Lets attrition be reported for the permanent workforce; expired-appointment terminations are concentrated in temporary and seasonal staff. Costs 7 MB (headcount table 32 MB) vs. 18 MB for both fields separately. |
| D25 | Small-cell rule (revises Stage 05 plan) | No suppression in `data/processed/`. Instead, a reliability rule at the display layer: rate measures return blank when the average headcount in the current filter is under 30, and the Data Notes page states the rule. Counts are always shown. | The source is public at record level, so suppressing aggregates protects no one; suppression would break additivity and the reconciliation to Stage 04 totals. The real risk of small groups is noisy rates, which the threshold addresses. |

### Decided 2026-12-11 (Stage 06 build; evidence in `docs/data_notes.md`, Stage 06)

| # | Decision | Outcome | Evidence |
|---|---|---|---|
| D26 | Occupational category coding (revises D21) | Harmonize `occ_cat_code` in Employment, Separations, and Accessions to the current OPM coding: majority category per (series, pay plan, grade) in Employment from May 2025. Fall back to the reported value for combinations no longer in use, then to the D21 lookup. OPM's value is kept as `occ_cat_reported`. | OPM re-coded ~690 (series, pay plan, grade) combinations in Oct 2024 (Clerical +140,690, Technical −139,345 in one month) and series 1101 again in Mar–Apr 2025. The D21 lookup used all months, so imputed separations kept the old coding while headcount used the new one, roughly halving FY2025+ clerical separation rates. Found in Stage 06 from an implausible Reshaping clerical ratio (0.79× expected). |

## 4. Repository layout

```
federal-workforce-people-analytics/
├── CLAUDE.md
├── PLAN.md
├── CHANGELOG.md
├── README.md
├── .gitignore
├── requirements.txt
├── data/
│   ├── raw/            # Parquet from API (gitignored)
│   ├── interim/        # DuckDB database file (gitignored)
│   └── processed/      # small aggregated tables for Power BI (committed if < ~50 MB)
├── src/
│   ├── 01_download.py
│   ├── 02_profile.py
│   ├── 03_build_warehouse.py
│   ├── 04_validate.py
│   ├── 04b_external_reference.py
│   ├── 05_aggregate.py
│   └── 06_model.py
├── sql/
│   ├── 03_01_load_views.sql
│   ├── 03_02_bands_and_mappings.sql
│   ├── 04_01_flow_reconciliation.sql
│   ├── 04_02_integrity_checks.sql
│   ├── 04_03_definition_sensitivity.sql
│   ├── seeds/              # category maps, reconciliation annotations
│   ├── 05_01_fact_tables.sql
│   └── 05_02_fact_checks.sql
├── tests/
├── powerbi/
│   └── FederalWorkforce.pbip   (+ .SemanticModel/ and .Report/ folders)
├── docs/
│   ├── reference/          # data dictionary, OPM notes
│   ├── data_notes.md       # constraints, caveats, period definitions
│   ├── kpi_definitions.md
│   ├── model_notes.md      # Stage 06 method, results, limitations
│   ├── measure_log.md      # every DAX measure explained in plain English, verified by Nick
│   ├── validation_log.md
│   └── ai_use.md
├── models/                 # Stage 06 model metadata (.json committed; fitted .pkl gitignored)
└── reports/
    ├── validation/ aggregate/ model/   # stage outputs: CSVs, summaries, Plotly HTML, README PNGs
    ├── screenshots/
    ├── FederalWorkforce_report.pdf
    └── executive_summary.md (or .pdf)
```

`.gitignore` must cover: `data/raw/`, `data/interim/`, `*.duckdb`, `.venv/`, `**/.pbi/localSettings.json`, `**/.pbi/cache.abf`.

## 5. Stages

Each stage ends with: a CHANGELOG entry, outputs listed below, and a short check that the outputs exist and make sense.

### Stage 00 — Scope and setup
- Create the repo, venv, `requirements.txt` (pandas, pyarrow, duckdb, requests, statsmodels, plotly, kaleido, openpyxl, pytest).
- Download the FWD Data Dictionary manually and save it to `docs/reference/`.
- Call the API list endpoints and record the available months and versions.
- Confirm or revise constraints 1–6 and decisions D1–D6. Record the results in `docs/data_notes.md`.
- **Gate:** if a person identifier exists, pause and re-plan the modeling stage.

### Stage 01 — Download
- `src/01_download.py`: pull current versions for each dataset and month in the window. Use retries with backoff for HTTP 429/500, skip files already downloaded, and write `data/raw/manifest.csv` (dataset, year, month, version, dataCapturedThrough, bytes, sha256).
- Expected total: roughly 1–2.5 GB, mostly Employment.

### Stage 02 — Profile
- `src/02_profile.py`: for each dataset, record the schema (columns, types), row counts per month, null and redacted shares per column, and code frequencies for the key categorical fields (separation code, accession code, occupation category, grade, length-of-service band, age band).
- Compare the codes to the dictionary and flag unknown codes.
- Output: `docs/data_notes.md` profile section plus `reports/profile/*.csv`.

### Stage 03 — Warehouse (DuckDB)
- Load the Parquet files as views. Create typed views `v_emp`, `v_acc`, and `v_sep`.
- Add derived fields:
  - **Length-of-service bands:** <1, 1–2, 3–5, 6–10, 11–20, 21+ years
  - **Grade bands:** GS 1–8, 9–12, 13–15, SES/other
  - **Age band,** as provided or rebanded
  - **Separation category:** Quit, Retirement (voluntary), Retirement (other/early), Transfer out, RIF, Termination/other
  - **Voluntary flag**
  - **Accession category:** New hire, Transfer in
  - **Period** (D3, boundaries per D19)
  - **Occupational category for separations** recovered via the D21 lookup
  - **Salary** nulled outside D15 bounds; **pay-population flag** per D16
  - **Event month** = effective month (D18), with a provisional flag for Jun–Aug 2026
- Keep the code-to-category mappings in a SQL file or seed CSV, not buried in Python.

### Stage 04 — Validate (the showcase stage)
Each check gets a row in `docs/validation_log.md`: check, method, result, pass/fail/explained, and what was done about it.
1. **Flow reconciliation:** for each month and agency, compare headcount(t) with headcount(t−1) + accessions(t) − separations(t). Quantify the gap and explain the sources: within-agency moves, timing, retroactive actions, records that aren't in pay status.
2. **External reconciliation:** compare computed headcount and monthly separation totals with figures on OPM's own FWD dashboards for 2–3 sample months. Record the differences and the reasons.
3. **Integrity:** duplicate rows, impossible values (negative length of service, salary outliers), months with missing agencies, the known Sep/Oct 2026 issues.
4. **Definition sensitivity:** separation rate with and without transfers out (D4). Show how much it moves.
5. Add `tests/` covering the band and mapping logic and the reconciliation queries.

### Stage 05 — Aggregate for Power BI
Build a star schema at month grain so the Power BI file stays small.
- `fact_headcount`: month × agency × sub-agency × occupation category × grade band × length-of-service band × age band → headcount, salary_sum, salary_count
- `fact_separations`: the same keys × separation category × voluntary flag → count, salary_sum
- `fact_accessions`: the same keys × accession category → count, salary_sum
- **Dimensions:** dim_date (calendar and federal fiscal year, period), dim_agency, dim_occupation_category, dim_grade_band, dim_los_band, dim_age_band, dim_separation_category, dim_accession_category
- Export to `data/processed/` as CSV or Parquet.
- **Small-cell rule:** suppress or flag cells with fewer than 10 people in public outputs.

### Stage 06 — Model (Python)
- **Tenure curve:** separation rate by length-of-service band. This is the segment-level answer to "when do people leave?"
- **Rate model:** Poisson GLM of segment separations with offset log(average headcount). Predictors: length-of-service band, grade band, occupation category, age band, plus agency or agency-size controls and fiscal-year fixed effects (D20). Government-wide population (D17). Check for overdispersion. Switch to negative binomial if needed. Report incidence rate ratios with 95% confidence intervals.
- Fit separately for **voluntary** and **all** separations. Fit on the Baseline period, then compare against the Reshaping period.
- **Pay and retention:** average salary of leavers vs. headcount within the same grade band and occupation category. This is descriptive, not causal; say so.
- **Optional:** JOLTS benchmark comparing the computed federal quits rate with BLS figures.
- Outputs: tables in `data/processed/model_*.csv` (feed a Power BI page), Plotly HTML charts in `reports/`, and PNG exports for the README (D10).
- **Language rule:** "associated with", not "causes".

### Stage 07 — Power BI (PBIP)
**Setup**
- In Power BI Desktop: File > Options and settings > Options > Preview features. Enable **Power BI Project (.pbip) save option** and, if listed, **TMDL format**. Save as `powerbi/FederalWorkforce.pbip`.
- **Optional:** the Power BI Modeling MCP server (Microsoft, public preview). Requires Node.js.
  `claude mcp add powerbi-modeling -- npx -y @microsoft/powerbi-modeling-mcp@latest --start`
  Then: "Connect to 'FederalWorkforce' in Power BI Desktop". Commit to git before every MCP session (it has write access). It handles the model only (measures, tables, relationships, Power Query), not report page layout.
- Load the `data/processed/` tables through Power Query and set up a star-schema relationship model.

**Core DAX measures** (each one goes in `docs/measure_log.md` with its definition, formula, and a hand-check against a number from Stage 04)
- Headcount (end of month)
- Average Headcount (period)
- Separations; Voluntary Separations; Retirements; Transfers Out
- Separation Rate (monthly)
- Annualized Separation Rate
- Voluntary Separation Rate
- Separation Rate — Agency view (includes transfers out)
- Accessions; New Hires; Hire Rate
- Net Change (Accessions − Separations)
- Average Salary
- Leaver vs. Headcount Salary Gap

**Report pages**
1. **Workforce Overview:** KPI cards, headcount trend with period shading, composition by occupation category, grade, tenure, and age.
2. **Attrition:** separation rate trend by category, tenure curve, voluntary vs. all, agency ranking, drill-through to an agency detail page.
3. **Hiring and Net Flow:** accessions vs. separations, hire rate, accession mix, net change by agency. *Before building: settle the FY2022 transfers-in open item below.*
4. **Pay and Retention:** salary by grade band, leaver vs. headcount salary, model rate ratios as a forest-style chart from Stage 06 output. *Before building: settle the salary small-group open item below.*
5. **Data Notes:** definitions, period definitions, known caveats, source and refresh date. Shows validation discipline inside the report.
- **Optional:** a JOLTS benchmark page.

**Open items** (to settle before the page named; a resolved item becomes a decision in section 3 or is struck through with the date)
- **Before Hiring and Net Flow:** FY2022 transfers in spiked to 55,398, about three times a normal year. Investigate whether it is real (a reorganization) or a coding artifact before the page shows it (raised 2026-12-13).
- **Before Pay and Retention:** should salary averages get a small-group rule like D25? A mean over a handful of employees is noisy too, but D25 covers only rates, so the measures follow the spec for now: no threshold. Decide when the page shows salary by agency or segment, where small groups appear (raised 2026-12-14).
- **Design, not urgent:** the lead-in exclusion (`is_lead_in = False`) lives only in the report-level filter. Measures referenced outside the report (e.g. a DAX query) would include Sep 2017 unless the query adds the filter (raised 2026-12-13).
- **Tooling:** the Power BI Modeling MCP server runs `@latest`; a release on 2026-12-13 forced a new EULA acceptance. Consider pinning a version (raised 2026-12-13).

### Stage 08 — Deliverables
- One screenshot per page in `reports/screenshots/`, embedded in the README.
- PDF export of the report.
- A 2–3 minute walkthrough video (filtering, drill-through, tooltips), unlisted, linked in the README.
- `reports/executive_summary`: one page with 3–5 findings, what's uncertain, and suggested actions.
- README sections: question, data, approach, key findings, validation summary, how to run, Power BI notes, limitations, AI use.
- LinkedIn Featured: repo plus video.

## 6. Honesty and materials rules
- Code and SQL were directed through Claude Code and reviewed by Nick. The README and resume say exactly that. Don't claim hand-written SQL depth.
- Nick must be able to explain every DAX measure and every validation check in an interview. `docs/measure_log.md` is the study guide.
- This is real public data, unlike Ironwood (synthetic), but it's federal, not private sector. Describe findings as federal-workforce patterns, not general industry facts.
- No causal claims from descriptive pay comparisons or observational rate models.

## 7. Definition of done
- [ ] Stages 00–08 complete, each with a CHANGELOG entry
- [ ] `validation_log.md` covers all Stage 04 checks with results
- [ ] `measure_log.md` covers every DAX measure, each hand-checked
- [ ] PBIP project opens cleanly from a fresh clone (with `data/processed/` present)
- [ ] README with screenshots, PDF, video link, executive summary
- [ ] Resume bullet and LinkedIn entry drafted from what was actually built
