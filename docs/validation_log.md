# Validation Log

Stage 04 checks on the warehouse built in Stage 03. Every number here is reproducible:

```
python src/04_validate.py            # checks 1, 3, 4: SQL in sql/04_*.sql, outputs in reports/validation/
python src/04b_external_reference.py # check 2: OPM published figures
python src/05_aggregate.py            # Stage 05 fact checks (F01-F10)
python src/06_model.py                # Stage 06 model (see docs/model_notes.md)
pytest                               # check 5
```

Status key: **Pass** = meets its threshold. **Explained** = a gap or flag whose cause is identified and documented. **Partly explained** = cause identified for most of it, with a stated residual.

## Summary

| # | Check | Method | Result | Status | Action |
|---|---|---|---|---|---|
| 1 | Flow reconciliation | headcount(t) vs. headcount(t−1) + accessions(t) − separations(t), per agency and month, on three event bases | Government-wide mean monthly gap 0.17% of headcount in Baseline; 83% of large agency-month gaps traced to a mechanism | Partly explained | Mechanisms documented; Sep/Oct 2025 timing noted for the report; D22 |
| 2 | External reconciliation | Reproduce figures published on data.opm.gov and its Table Builder | Headcount exact (4 months); monthly separations and accessions within 0.32%; DRP takers +0.13%; "change since Jan 20, 2025" within 2.0% | Pass | Table Builder confirms effective-date attribution (D18) |
| 3 | Integrity | 22 checks: row counts, duplicates, impossible values, missing agencies, dates, mappings, window, occupational coding | 10 Pass, 8 Info, 4 Flag, all explained (I17–I18 added in Stage 06; the earlier "11 Pass, 5 Info" was a miscount of 9 Pass, 7 Info) | Explained | Jun 2026 duplicates: D22 |
| 4 | Definition sensitivity | Rates under D4 (transfers), D5 (DRP), D18 (basis) | Transfers move the government-wide rate 0.5–2.2 points but reorder agencies a lot; DRP adds 4.3 points to FY2025 voluntary attrition | Explained | Agency pages must state the definition; report voluntary with and without DRP |
| 5 | Tests | pytest on synthetic data, running the real SQL | 104 passed (18 new reconciliation, 5 new fiscal-year) | Pass | — |

## 1. Flow reconciliation

**Method.** `sql/04_01_flow_reconciliation.sql` builds every agency × month (137 agency codes × 108 months, with absent agencies set to headcount 0 so nothing disappears) and computes

> gap(t) = headcount(t) − [headcount(t−1) + accessions(t) − separations(t)]

on three bases: **effective month** (D18, the project standard), **file month**, and a diagnostic **month-end lag model** that moves retirements and DRP exits to the following month. Agency gaps sum exactly to the government-wide gap (tested).

**Government-wide result** (months from Nov 2017; `rec_flow_govt.csv`):

| Period | Months | Mean absolute gap, effective | File month | Lag model | Effective, % of headcount | Cumulative gap |
|---|---|---|---|---|---|---|
| Baseline | 86 | 3,648 | 3,716 | 2,728 | 0.17% | −51,923 |
| Reshaping | 16 | 20,418 | 17,812 | 8,617 | 0.93% | −12,519 |
| After | 4 | 7,403 | 7,797 | 7,637 | 0.37% | −12,945 |

- Over the whole window the cumulative gap is **−85,400**, or 3.8% of the 2.27M recorded separations. Headcount falls slightly faster than the recorded flows explain (about −800 a month).
- The lag model cuts the Baseline error by 25% and the Reshaping error by 58%. That is the evidence for the largest mechanism below.
- In Reshaping the file-month basis reconciles better than the effective basis. Sep 30 DRP exits are processed in October files, so the file basis behaves like a lag model by accident.

**Agency-months within tolerance** (agencies with ≥ 1,000 staff):

| Period | Agency-months | Within 0.5% | Within 1% | Within 1% on effective or lag basis |
|---|---|---|---|---|
| Baseline | 3,487 | 75.5% | 90.9% | 93.7% |
| Reshaping | 615 | 55.3% | 68.5% | 86.2% |
| After | 144 | 80.6% | 91.7% | 91.7% |

**Mechanisms.** 354 agency-months have a large gap (|gap| > 100 and > 1% of prior headcount; `rec_gap_flags.csv`). Each is assigned the first mechanism that fits. Data-driven rules come first, then researched annotations kept as data in `sql/seeds/reconciliation_annotations.csv`. Chart: `reports/validation/gap_mechanisms.html`.

| Mechanism | How it's identified | Agency-months | Share of flagged gap |
|---|---|---|---|
| Month-end effective dates | Lag model at least halves the gap. Retirements (Dec 31) and DRP exits (Sep 30) are effective on the last day, so the person is still in that day's snapshot and leaves the next one. | 123 | 37.5% |
| Non-pay status (school year) | Annotation: DoD Education Activity staff leave the snapshot each June and return in August with no personnel action | 17 | 11.2% |
| Rescinded actions | Annotation: Feb 2025 dip and Mar 2025 recovery at Army, Treasury, DoD, USDA, and Interior with few separations. Consistent with the reversed probationary terminations; cancelled actions are removed from later file versions (Stage 02 §H). | 10 | 8.5% |
| Seasonal non-pay status | Seasonal-schedule staff account for at least half the gap (IRS, Forest Service, Park Service) | 28 | 6.9% |
| Partial submission | Annotation: HHS Oct–Dec 2020 (OS, FDA, NIH, CDC down 10–20%) and DoD Sep 2025 (DLA, DCSA, Commissary down ~25%), each recovering with no flows | 5 | 6.3% |
| Reverses within one month | The neighbouring month's gap cancels at least 75% of it (e.g., SBA COVID-era term appointments ending at month-end, May 2022) | 41 | 4.8% |
| Reorganization without matching action | Annotation: Army Medical Command → DoD Military Treatment Facilities, Jul–Sep 2022. DoD recorded ~39.5K transfers in; Army recorded no matching transfers out. | 3 | 4.1% |
| Duplicate submission | Annotation, confirmed by check I03: Jun 2026 | 3 | 3.5% |
| Missing submission | Agency absent this month or last | 6 | 0.3% |
| **Unexplained** | None of the above | 118 | **16.8%** |

**Residual.** The largest unexplained agency-months are HHS May 2020 (−3,841, −4.6%), Treasury Jan 2026 (−3,378), DHS Jan 2022 (−2,467), and a recurring USDA June gain (+1.6K to +2.1K in 2018–2021) that the seasonal rule doesn't catch, probably temporary non-seasonal firefighting appointments returning from non-pay status. These are left as unexplained rather than forced into a category.

**Consequences for the report.**
- Separations are counted by effective month (D18), but someone separating on Sep 30 is still in the September headcount. Around Sep 2025 the headcount drop therefore shows one month after the separations. Stage 07 report text must say so.
- Monthly agency-level headcount changes can be distorted by reporting artifacts. Rates use averaged headcount, so a one-month dip moves an annual denominator by under 0.1%.

## 2. External reconciliation

Figures published on data.opm.gov ("Data as of October 2026"; read 2026-12-08). Those reflect files through Oct 2026, past this project's window, so `src/04b_external_reference.py` reads the Sep/Oct 2026 Employment row counts from Parquet footers and saves the small Sep/Oct 2026 Separations and Accessions files to `data/raw/external/` (never loaded into the warehouse). Output: `reports/validation/external_reference.csv`.

| ID | Published figure | Our figure | Difference | Status |
|---|---|---|---|---|
| E1 | 2,020,602 "Federal civilian employees currently serving" | 2,020,602 rows in the Oct 2026 Employment file | 0 | **Pass**: headcount = row count is OPM's definition |
| E2 | 141,157 DRP takers | 141,334 with `drp_indicator = Y` in files through Oct 2026 (139,960 through Aug 2026) | +177 (+0.13%) | **Pass**: likely revision timing or a narrower DRP definition |
| E3 | −259,397 change "since January 20, 2025" | −254,135 = accessions − separations effective Feb 2025 onward (−253,679 from Jan 2025) | +5,262 (2.0%) | **Pass**: OPM's figure is flow-based; we can't apply a Jan 20 day cutoff with month-level dates |
| E4 | Table Builder monthly totals, 3 months × 3 datasets | See below | ≤ 0.32% | **Pass** |

E3 is a finding in itself. The snapshot headcount fell by **283,983** from Jan 2025 to Oct 2026, about 30K more than the flow-based headline. That difference is the negative cumulative reconciliation gap from check 1. A headcount change and a net-flow figure are not interchangeable, and the report should say which one it uses.

**E4: Table Builder monthly totals (looked up 2026-12-11).** In [Table Builder](https://data.opm.gov/explore-data/data/table-builder), each dataset was run for a single month with one simple row field, and the Total read off. Data on the site is "as of October 2026".

| Month | Dataset | Ours, effective month | Ours, file month | OPM Table Builder | OPM − ours (effective) |
|---|---|---|---|---|---|
| Sep 2024 | Employment | 2,313,216 | — | 2,313,216 | 0 |
| Sep 2025 | Employment | 2,190,219 | — | 2,190,219 | 0 |
| Mar 2026 | Employment | 2,023,318 | — | 2,023,318 | 0 |
| Sep 2024 | Separations | 20,207 | 20,311 | 20,209 | +2 (0.01%) |
| Sep 2025 | Separations | 132,949 | 120,540 | 132,960 | +11 (0.01%) |
| Mar 2026 | Separations | 14,049 | 21,531 | 14,094 | +45 (0.32%) |
| Sep 2024 | Accessions | 21,063 | 20,888 | 21,063 | 0 |
| Sep 2025 | Accessions | 12,259 | 11,632 | 12,261 | +2 (0.02%) |
| Mar 2026 | Accessions | 10,895 | 14,204 | 10,898 | +3 (0.03%) |

- **Employment matches exactly** in all three months.
- **Table Builder attributes events by effective date.** Sep 2025 separations are 132,960, beside our effective count (132,949), not our file-month count (120,540). That supports D18.
- **The small differences are late reports and revisions.** OPM's data includes the Sep and Oct 2026 files; ours stops at Aug 2026. Adding the actions in those two files that are effective in each month (from `data/raw/external/`) closes Sep 2024 separations exactly (20,207 + 2 = 20,209). For the 2025–26 months, adding all late reports overshoots OPM by 19–166. That is consistent with later file versions also removing cancelled actions (Stage 02 §H), and possibly with the incomplete Sep 2026 DoW submissions flagged on the site being held back.
- **Status: Pass.** All nine figures are within 0.32%, and every difference points the way the known reporting lag predicts.

**Caveat on E1–E3.** OPM's site flags Sep 2026 Department of War submissions as incomplete and the Oct 2026 USDA payroll file as missing. E1–E3 compare against headline figures built on that same data, so they test that we read the files the way OPM does, not that the figures are complete. The analysis itself is unaffected: the window ends Aug 2026 (D2) and check I13 confirms no rows after it.

## 3. Integrity checks

`sql/04_02_integrity_checks.sql` → `reports/validation/chk_results.csv`.

| ID | Check | Value | Threshold | Status | Note |
|---|---|---|---|---|---|
| I01a–c | Row counts match manifest (Employment, Separations, Accessions) | 0, 0, 0 | = 0 | Pass | |
| I02 | Exact-duplicate rows, background | 3.21% | — | Info | See below |
| I03 | Duplicate spikes (sub-agency-months) | 5 | = 0 | **Flag → Explained** | Jun 2026 duplicate submission; fixed in Stage 05 (D22) |
| I04 | Negative length of service | 7 | = 0 | **Flag → Explained** | 7 accession records (new hires whose service computation date falls after their start date; worst −10 years). Already mapped to `los_band` Unknown. No action. |
| I05 | Length of service > 60 years | 7,184 | — | Info | Plausible but rare; kept |
| I06 | Length of service longer than working-age span | 726 | < 0.01% of rows (23,399) | Pass | E.g., age 25–29 with 16 years of service. 0.0003% of rows; kept. |
| I07a | Salary below D15 floor, nulled | 21,601 | — | Info | Employment |
| I07b | Salary above D15 ceiling, nulled | 29 | — | Info | Employment |
| I07c | Salary nulled by D15 bounds | 35,549 | — | Info | Separations + Accessions |
| I08 | Agency missing from a month inside its span | 16 | = 0 | **Flag → Explained** | 10 small agencies absent from Apr 2025, 2 from Jun 2026, plus GE 2021-09, IG 2022-10/11, IP 2024-05. All small; classified "Missing submission" in check 1. |
| I09 | Government-wide headcount move > 1% in a month | 4 | — | Info | Feb 2025 −1.41%, Sep 2025 −1.28%, Oct 2025 −4.23%, Jan 2026 −1.89%: all Reshaping events |
| I10 | Event effective after its file month | 0 | = 0 | Pass | |
| I11 | Event effective before the window | 3,282 | — | Info | Late-reported; excluded from facts |
| I12 | Unmapped category codes | 0 | = 0 | Pass | |
| I13 | Data after Aug 2026 (OPM-flagged Sep 2026 DoW and Oct 2026 USDA issues) | 0 | = 0 | Pass | Window ends Aug 2026 (D2) |
| I14 | D21 lookup agreement with reported category | 99.43% | ≥ 99% | Pass | |
| I15 | Largest Unknown share among band fields | 0.060% | < 0.1% | Pass | Occupational category (0.064% before D26) |
| I16 | Transfers out per transfer in | 1.62 | known issue | **Flag → Partly explained** | See below |
| I17 | Rows re-coded to the current occupational coding (D26) | 6.4% of employee-months | — | Info | Added in Stage 06. Separations 6.6%, accessions 5.6%; 0% from May 2025 |
| I18 | Largest Administrative/Technical/Clerical headcount step at the OPM re-codings | 1.21% | < 2% | Pass | Added in Stage 06. Sep→Oct 2024 and Mar→Apr 2025; as reported, Clerical rose 141% |

**Duplicates (I02, I03).** There is no person ID, so a duplicate means an identical row across all 64 columns (hashed). About 3.2% of employee-months have an identical twin, concentrated in heavily redacted sub-agencies (IRS, CBP, ICE, DOJ components), where redaction blanks the pay, location, and other fields that would tell people apart. That background also drifts with headcount (IRS: 12–15% of rows). A duplicate *submission* is a one-month jump, so each sub-agency-month is compared with the median of the seven months centred on it. Spikes are ≥ 500 excess rows and ≥ 5% of that month's rows. Five qualify:

| Month | Sub-agency | Rows | Duplicate rows | Excess over local median |
|---|---|---|---|---|
| Jun 2026 | DD34 Defense Commissary Agency | 19,172 | 9,050 | 8,918 |
| Jun 2026 | DD01 Office of the Secretary of Defense | 4,998 | 2,458 | 2,428 |
| Jun 2026 | DD06 | 1,985 | 859 | 859 |
| Jun 2026 | ARXF (Army) | 1,647 | 815 | 815 |
| May 2026 | DD15 | 1,318 | 661 | 658 |

This corrects Stage 02's reading of June 2026. Version history shows v1 was missing ~72K rows (1,953,300), v2 filled the gap (2,029,748), and the current v3 (2,035,533) **over-corrects**, repeating records in these sub-agencies. June 2026 headcount is overstated by about 13,000 (0.64%).

**Transfer asymmetry (I16).** Government-wide, transfers between covered agencies should pair up: a transfer out of one agency and a transfer in to another. Instead there are 1.62 transfers out per transfer in (Baseline 1.56, Reshaping 3.2). The data dictionary doesn't define transfer scope. Two explanations fit, neither verifiable from the files: (a) transfers to federal employers outside FWD coverage (for example the Postal Service, intelligence agencies, legislative and judicial branches) have no matching accession, and (b) some receiving agencies record a transfer as a new appointment. The 2025 jump fits the hiring freeze cutting transfers in while transfers out continued. Consequence: a government-wide hire rate that includes transfers in is not comparable with one that excludes them (check 4).

## 4. Definition sensitivity

`sql/04_03_definition_sensitivity.sql` → `sens_rates_fy.csv`, `sens_rates_agency.csv`. Rates are annual: events ÷ average month-end headcount × 100, annualized for FY2026 (11 months).

| FY | Separation rate, agency view (D4, incl. transfers) | Federal-wide (excl. transfers) | Difference (points) | Voluntary (D5) | Voluntary excl. DRP | File-month basis | Effective vs. file (points) |
|---|---|---|---|---|---|---|---|
| 2018 | 11.24 | 9.96 | 1.28 | 6.72 | 6.72 | 11.30 | 0.06 |
| 2019 | 11.50 | 9.83 | 1.67 | 6.88 | 6.88 | 11.45 | −0.05 |
| 2020 | 10.37 | 8.89 | 1.48 | 6.09 | 6.09 | 10.29 | −0.08 |
| 2021 | 11.51 | 10.09 | 1.42 | 7.19 | 7.19 | 11.64 | 0.13 |
| 2022 | 13.38 | 11.16 | 2.22 | 8.47 | 8.47 | 12.79 | −0.59 |
| 2023 | 10.90 | 9.04 | 1.86 | 6.64 | 6.64 | 11.27 | 0.37 |
| 2024 | 9.76 | 8.30 | 1.46 | 6.01 | 6.01 | 9.95 | 0.19 |
| 2025 | 16.28 | 15.56 | 0.72 | 11.55 | **7.27** | 15.54 | −0.74 |
| 2026* | 10.50 | 9.98 | 0.52 | 7.46 | 6.17 | 11.48 | 0.98 |

\*11 months, provisional from Jun 2026.

- **D4, government-wide:** excluding transfers lowers the rate by 0.5–2.2 points. That's modest and stable.
- **D4, agency level:** this is where the definition matters. For FY2024 (40 agencies with ≥ 1,000 staff), the rank correlation between the two definitions is only **0.79**, the mean rank shift is 5.4 places, and the largest is 19. OPM falls from 18th to 37th (44% of its separations are transfers to other agencies); Education, HUD, and Labor move 12–16 places. In FY2025 DRP exits dominate and the ranking barely changes (correlation 0.996). **Any agency ranking must state which definition it uses.**
- **D5 and DRP:** DRP adds 4.3 points to FY2025 voluntary attrition. Without DRP, voluntary attrition was 7.3%, close to FY2021 (7.2%) and below the FY2022 quit-wave peak (8.5%). The report shows both.
- **D18 basis:** for complete years, effective and file-month rates differ by at most 0.74 points. FY2026 differs by 0.98, consistent with its provisional months.
- **Hire rate:** excluding transfers in lowers it by 0.1–2.6 points (FY2022: 14.24% vs. 11.68%).

## 5. Tests

`pytest`: **104 passed**. New in Stage 04:
- `tests/test_reconciliation.py` (18 tests): builds synthetic `emp`/`sep`/`acc` tables, runs the real `04_01` SQL, and checks gaps for balanced flows, an unrecorded exit, transfers recorded on both sides vs. only by the receiver, the agency-to-government sum, month-end timing and the lag model (including DRP quits vs. ordinary quits), late-reported actions on each basis, missing months, seasonal non-pay status, and each mechanism rule.
- `tests/test_bands.py`: 5 cases for the new `fiscal_year()` macro.

One real defect was found while writing these: `hc_missing` was NULL instead of false for an agency's rows before its first appearance. It didn't affect any count (`WHERE hc_missing` treats NULL as false) but was fixed.

## Decisions from Stage 04 (approved 2026-12-11)

| # | Proposal | Why |
|---|---|---|
| D22 | In Stage 05, keep one copy of each exact-duplicate row in the five spike sub-agency-months only (DD34, DD01, DD06, ARXF in Jun 2026; DD15 in May 2026). This removes 13,843 rows. Log the count. | Check I03. Background duplicates elsewhere are real people with identical redacted profiles and must stay. Deduplicating the spike months also removes about 165 legitimate background copies (1.2% of the removed rows), an acceptable error. |
| D23 | The federal-wide view excludes transfers in from hires, as D4 excludes transfers out from separations. | Check 4 and I16. Without this the federal-wide hire and separation rates are inconsistent. |

## Stage 05: fact table checks (2026-12-11)

The Power BI tables in `data/processed/` must reproduce the warehouse and Stage 04 exactly. `sql/05_02_fact_checks.sql` → `reports/aggregate/chk_facts.csv`.

| ID | Check | Value | Threshold | Status |
|---|---|---|---|---|
| F01 | D22 rows removed match the Stage 04 duplicate counts | 13,843 of 13,843 | all 5 sub-agency-months match | Pass |
| F02 | Headcount = Employment rows − D22 removals, every month | 0 mismatched months | = 0 | Pass |
| F03 | Salary sum = pay-population salary − D22 removals | max monthly difference $0.00 | < $1 | Pass |
| F04 | Separations = Stage 04 effective-month counts, every month | 0 mismatched months (2,270,175 total) | = 0 | Pass |
| F05 | Accessions = Stage 04 effective-month counts, every month | 0 mismatched months (2,292,660 total) | = 0 | Pass |
| F06 | Fact keys missing from a dimension (22 relationships) | 0 | = 0 | Pass |
| F07 | Duplicate dimension keys (9 dimensions) | 0 | = 0 | Pass |
| F08 | Stage 04 annual rates reproduced from the facts, FY2018–FY2025 (6 rates) | max difference 0.00 points | < 0.005 | Pass |
| F09 | Months covered (headcount 108, separations 107, accessions 107) | 0 mismatches | = 0 | Pass |
| F10a | Separations: excess exact duplicates in spike sub-agency-months | 0.25% of rows | — | Info |
| F10b | Accessions: excess exact duplicates in spike sub-agency-months | 1.73% of rows | — | Info |

**F08 and FY2026.** FY2026 differs slightly from Stage 04 (separation rate 10.51% vs. 10.50%) because D22 removed the June and May 2026 duplicates, which lowers that year's average headcount. That difference is intended.

**F10: duplicates in the event files.** Stage 04 checked Employment only. The same rolling-median spike test on Separations and Accessions finds spikes, but none behaves like a duplicate submission, so D22 stays limited to Employment (`reports/aggregate/chk_event_dup_spikes.csv`):
- *Redaction background:* IRS Sep 2025 separations are 14.4% duplicates, against 13.7% in IRS Employment the same month.
- *Same-day cohorts:* a group hired or separated on the same day in the same series and grade shares a service date, length of service, and age band, and looks identical once location and pay are redacted. IRS accessions run 46–71% duplicates in every hiring wave; State (ST00) and Air Force (AF0R) separations run ~60% every August. Employment snapshots don't show this, because people diverge over time.
- *Upper bound:* if every spike were a true duplicate, it would be 0.25% of separations (most of it the IRS background above) and 1.7% of accessions. Neither changes a rate materially.

## Stage 06: occupational coding check (2026-12-11)

**Finding.** The first Stage 06 model run showed Reshaping clerical exits at 0.79× what Baseline patterns predicted, when nearly every other group ran at about 2×. Tracing it:
- Clerical headcount jumps from 99,345 (Sep 2024) to 240,035 (Oct 2024), while Technical falls from 363,890 to 224,545. That's a mirror image, so people are moving between categories, not joining or leaving.
- Comparing category by (series, pay plan, grade) month to month across all 108 months finds exactly **two OPM re-codings**:
  - **Oct 2024:** 694 combinations, 154,510 employee-months. Mostly Technical → Clerical: 1802 Compliance Inspection and Support, 0303 Miscellaneous Clerk and Assistant, 0592 Tax Examining, 0203, 2005, 0503, and others. Also 1001 and 2001 Administrative → Clerical.
  - **Mar–Apr 2025:** series 1101 General Business and Industry, Administrative → Clerical (~33K).
- Nothing else in Oct 2017 – Sep 2024 or after Apr 2025.

**Why the checks missed it.** The separations occupational category has been missing since June 2024, and the D21 lookup filling it took the majority category over all months (mostly the old coding), while headcount carried the new coding. From FY2025, clerical separations were therefore counted against a headcount almost twice as large, and the clerical rate appeared to fall from ~22% to 6–9%. Every Stage 04 and Stage 05 check tests totals, which were correct. The D21 backtest (I14, 99.43%) could not see it either, because it was run on records from before the change.

**Fix (D26).** Every row of `emp`, `sep`, and `acc` gets the current coding: the majority category per (series, pay plan, grade) in Employment from May 2025, which reproduces OPM's current coding exactly (0 of 33.6M employee-months differ). OPM's value is kept as `occ_cat_reported`. Results after rebuilding Stages 03–06:

| Check | Result |
|---|---|
| I17: rows re-coded | 6.4% of employee-months (separations 6.6%, accessions 5.6%) |
| I18: largest A/T/C step at the re-coding months | 1.21% (was 141%) |
| Clerical separation rate, half-years 2024–26 | 11.9%, 12.4%, 14.3%, 27.0% (DRP), 11.4%: no break |
| Stage 04 outputs | Identical (compared row by row; only export row order changed, now fixed with `ORDER BY ALL`) |
| Stage 05 F01–F10, KPI reference values, FY rates | Identical |
| Stage 05 fact tables | `fact_headcount` 9.81M → 10.16M rows (39.8 MB in all); harmonized codes create some new cell combinations |
| Tests | 125 passed (7 new: resolution priority and the current-coding lookup) |

**Also found in Stage 06: separations with blank grade from 2024.** The share of separations with a blank pay plan and grade (grade band Unknown) is about 0.01–0.03% through 2023, then 0.93% (2024), 2.89% (2025), and 1.32% (2026). Employment has almost no such rows. This is probably part of the same upstream change that removed the occupational category in June 2024. These exits can't be matched to a headcount cell, so the rate model drops them (0.66% of Baseline and 3.31% of Reshaping separations, in all). See `docs/model_notes.md`, limitation 1. Reports that count separations (Stage 07) keep them, under grade band Unknown.
