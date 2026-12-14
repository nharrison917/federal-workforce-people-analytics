# Measure Log

Every DAX measure in `powerbi/FederalWorkforce.pbip`: what it means in plain English, the formula, why it is written that way, and a hand-check against a reference value computed outside Power BI. Definitions follow `docs/kpi_definitions.md`. Reference values come from `reports/aggregate/kpi_reference_values.csv` (Stage 05, computed in DuckDB from the same Parquet files Power BI loads).

All measures live in the `_Measures` table. The formulas below are copied from the model's TMDL files (`powerbi/FederalWorkforce.SemanticModel/definition/tables/_Measures.tmdl`), which are the source of truth.

## Model settings the measures depend on

| Setting | Value | Why it matters to the measures |
|---|---|---|
| Report filter | `dim_date[is_lead_in] = False` on all pages | Hides the Sep 2017 lead-in month. Without it, a total over the whole window would average 108 months instead of 107. |
| Relationships | 23, all many-to-one, single direction, dimension filters fact | A filter on any shared dimension reaches all three fact tables; category dimensions filter only their own fact. |
| Auto date/time | Off | No hidden date tables; measures use `dim_date` only. |
| Time intelligence | Not used | `dim_date` is month grain with fiscal columns built in Stage 05, so measures use plain filters and `MAX(dim_date[month])`. |
| Date-column filter behavior | Automatic | `dim_date` is not marked as a date table, but its relationships join on `month`, a dateTime column. DAX then treats it like one: a `CALCULATE` filter on `dim_date[month]` also removes every other `dim_date` filter, including the report's `is_lead_in` filter. A filter on another column (e.g. `month_label`) does not; `KEEPFILTERS` turns the behavior off. Verified with a DAX query 2026-12-13. Measures still write `REMOVEFILTERS ( dim_date )` where they depend on it, so the intent is visible. |

## Workforce size

### Headcount

**Plain English:** the number of employees in pay status at the end of the last month in the selection. For FY2024 that is the September 2024 snapshot.

```dax
Headcount =
VAR LastMonth = MAX ( dim_date[month] )
RETURN
    CALCULATE ( SUM ( fact_headcount[headcount] ), dim_date[month] = LastMonth )
```

**Why written this way:** headcount is a snapshot (semi-additive). Summing across months counts the same people once per month: a plain `SUM` gives 27,407,556 for FY2024, twelve times the true size. `MAX` finds the last month in the current filter context, and `CALCULATE` filters to that one month. Because `dim_date[month]` is the date column the relationships use, that filter also removes every other `dim_date` filter (fiscal year, `is_lead_in`; see model settings). That is harmless here, because the last month always lies inside them. *(Corrected 2026-12-13: an earlier version said the other date filters stay in place.)*

**Format:** `#,0`

| Hand-check | Reference | Power BI | Result |
|---|---|---|---|
| FY2024 row (Sep 2024) | 2,313,216 | 2,313,216 | Match |
| FY2026 row (Aug 2026) | 2,024,832 | 2,024,832 | Match |

Checked 2026-12-11.

### Average Headcount

**Plain English:** the mean of the month-end headcounts of the months in the selection. It is the denominator of every rate.

```dax
Average Headcount =
AVERAGEX ( VALUES ( dim_date[month] ), [Headcount] )
```

**Why written this way:** `VALUES(dim_date[month])` lists the months in the current filter context (12 for a fiscal year). `AVERAGEX` evaluates `[Headcount]` once per month and averages the results. It works because of **context transition**: a measure referenced inside an iterator is wrapped in an implicit `CALCULATE`, which turns the current row's month into a filter. Without that, every row would see all 12 months and return the September figure. The definition uses only months inside the selection, so it works for any slicer combination (`kpi_definitions.md`, conventions).

**Format:** `#,0`

| Hand-check | Reference | Power BI | Result |
|---|---|---|---|
| FY2024 | 2,283,963 | 2,283,963 | Match |
| FY2026 (11 months) | 2,041,516 (DuckDB) | 2,041,516 | Match |
| Whole window, Oct 2017 – Aug 2026 (107 months) | 2,167,183 (DuckDB) | 2,167,183 | Match; confirms the lead-in filter (108 months would give 2,166,448) |

Checked 2026-12-11.

### Headcount Change

**Plain English:** headcount at the end of the selection minus headcount at the end of the month before it. For FY2025, Sep 2025 minus Sep 2024. Not the same as Net Change: see `kpi_definitions.md` and the FY2025/FY2026 rows below.

```dax
Headcount Change =
VAR FirstMonth = MIN ( dim_date[month] )
VAR PriorMonth = EDATE ( FirstMonth, -1 )
VAR FirstMonthInModel = CALCULATE ( MIN ( dim_date[month] ), REMOVEFILTERS ( dim_date ) )
VAR PriorHC =
    CALCULATE ( SUM ( fact_headcount[headcount] ), REMOVEFILTERS ( dim_date ), dim_date[month] = PriorMonth )
RETURN
    IF ( FirstMonth > FirstMonthInModel, [Headcount] - PriorHC )
```

**Why written this way:**
- **The prior month lies outside the selection.** For FY2018 it is the Sep 2017 lead-in month, which the report filter hides; this is the measure D2 loaded it for. `REMOVEFILTERS ( dim_date )` clears all date filters inside this one calculation; filters from other dimensions (agency, grade, …) still apply, so an agency's change compares that agency's two snapshots. The date-column behavior in model settings would clear them anyway (tested: the measure gives the same results without it), but the explicit version states the intent and does not depend on how the relationship is typed.
- **Guard against a silent wrong answer.** If no earlier month exists (a selection starting at Sep 2017 itself), `PriorHC` is BLANK and `[Headcount] − BLANK` would return the full headcount, since BLANK acts as 0 in arithmetic. The `IF` returns BLANK instead. It tests whether the prior month exists in the model, not whether `PriorHC` is blank, so a segment with no one in the prior month correctly shows +N.
- `EDATE ( date, -1 )` moves back one calendar month.
- No D25 threshold: it is a count.

**Format:** `+#,0;-#,0;0`

| Hand-check | Reference | Power BI | Result |
|---|---|---|---|
| FY2018–FY2026, every fiscal year | DuckDB (e.g. FY2024 +52,200; FY2025 −122,997; FY2026, 11 months, −165,387) | Same | Match, all 9 years |
| Oct 2017 (prior month is the hidden lead-in) | −2,298 | −2,298 | Match; confirms the measure reaches Sep 2017 |
| Whole window, Oct 2017 – Aug 2026 | −62,915 (Aug 2026 − Sep 2017) | −62,915 | Match |
| Selection starting Sep 2017 (no filter) | BLANK (no prior month) | BLANK | Match; confirms the guard |
| FY2025, sum of per-agency changes | −122,997 | −122,997 | Match; adds across agencies |
| FY2025 / FY2026 vs. Net Change | −122,997 vs. −216,322; −165,387 vs. −48,467 | Same | Expected: Sep 2025 DRP exits count in September separations but leave the October snapshot |

Checked 2026-12-13.

## Attrition

### Separations

**Plain English:** the number of separation actions effective in the selected months (D18: effective month, not file month).

```dax
Separations = SUM ( fact_separations[separations] )
```

**Why written this way:** separations are a flow, so they add across months, agencies, and categories. A plain `SUM` is correct, unlike Headcount. A month or segment with no separations returns BLANK rather than 0.

**Format:** `#,0`

### Separations (federal-wide)

**Plain English:** separations excluding transfers out, which leave the agency but stay in federal service (D4).

```dax
Separations (federal-wide) =
CALCULATE ( [Separations], dim_separation_category[counts_federal_wide] = TRUE () )
```

**Why written this way:** `CALCULATE` adds a filter on the category dimension, which flows to `fact_separations` through the relationship. The rule lives on the dimension (`counts_federal_wide` is FALSE only for Transfer out), so the measure doesn't hard-code category names.

**Format:** `#,0`

### Months in Period

**Plain English:** the number of months in the selection. Used to annualize rates.

```dax
Months in Period = COUNTROWS ( VALUES ( dim_date[month] ) )
```

**Why written this way:** counted from `dim_date`, not from a fact table, so a month with no events in a small segment still counts as part of its period.

### Min Reliable Headcount

**Plain English:** the D25 reliability threshold. Rate measures return BLANK when average headcount is below it.

```dax
Min Reliable Headcount = 30
```

**Why written this way:** one place to change the rule; every rate measure references it.

### Separation Rate (agency view)

**Plain English:** all separations, including transfers out, per 100 employees per year. The default for comparing agencies, because the agency has to replace anyone who leaves.

```dax
Separation Rate (agency view) =
VAR AvgHC = [Average Headcount]
RETURN
    IF (
        AvgHC >= [Min Reliable Headcount],
        DIVIDE ( [Separations], AvgHC ) * 12 / [Months in Period]
    )
```

**Why written this way:**
- **Divide totals; never average rates.** Total separations ÷ average headcount weights every segment by its size, so the rate is correct at any level of aggregation.
- `* 12 / [Months in Period]` annualizes: a single month is ×12, a fiscal year ×1, so months, quarters, and years are on one scale.
- `IF` without an else branch returns BLANK below the D25 threshold; `DIVIDE` returns BLANK instead of an error on a zero denominator.
- `VAR` evaluates `[Average Headcount]` once.
- **Category slicing works without extra DAX.** `dim_separation_category` filters only `fact_separations`, so selecting Quit narrows the numerator and leaves the headcount denominator whole: the result is the quit rate.

**Format:** `0.00%`

### Separation Rate (federal-wide)

**Plain English:** separations excluding transfers out, per 100 employees per year. The default for government-wide trends.

```dax
Separation Rate (federal-wide) =
VAR AvgHC = [Average Headcount]
RETURN
    IF (
        AvgHC >= [Min Reliable Headcount],
        DIVIDE ( [Separations (federal-wide)], AvgHC ) * 12 / [Months in Period]
    )
```

**Why written this way:** identical to the agency view except the numerator, so the two differ only by the transfer-out definition (D4).

**Format:** `0.00%`

### Voluntary Separations

**Plain English:** quits plus voluntary retirements (D5). Includes Deferred Resignation Program exits, because OPM codes them as ordinary quits and retirements.

```dax
Voluntary Separations =
CALCULATE ( [Separations], dim_separation_category[is_voluntary] = TRUE () )
```

**Why written this way:** same pattern as the federal-wide count: the rule lives on the category dimension (`is_voluntary` is TRUE for Quit and Retirement - voluntary).

**Format:** `#,0`

### Voluntary Separations (excl. DRP)

**Plain English:** voluntary separations without DRP exits: the underlying quit and retirement level during the reshaping.

```dax
Voluntary Separations (excl. DRP) =
CALCULATE ( [Voluntary Separations], fact_separations[is_drp] = FALSE () )
```

**Why written this way:**
- The filter is on a **fact column**, not a dimension. `is_drp` has two values and no attributes, so Stage 05 left it on `fact_separations`.
- **Filters stack across columns.** The inner measure adds `is_voluntary = TRUE`, this one adds `is_drp = FALSE`; `CALCULATE` combines filters on different columns with AND.
- A `column = value` filter argument **replaces** any existing filter on that same column, so a slicer set to DRP = Yes cannot defeat the exclusion. Filters on other columns (for example `sep_group`) still apply.

**Format:** `#,0`

### Retirements

**Plain English:** voluntary, early-out, and other retirements in the selected months.

```dax
Retirements =
CALCULATE ( [Separations], dim_separation_category[is_retirement] = TRUE () )
```

**Why written this way:**
- Same dimension-flag pattern as Voluntary Separations. `is_retirement` is TRUE for "Retirement - voluntary" and "Retirement - early out / other", so no category names are hard-coded.
- **Not a subset of voluntary.** Voluntary retirements count in both measures; early-out and other retirements count only here.
- **Filters on different columns intersect.** With a `sep_group` slicer set to Quit, the measure returns BLANK: "Quit AND a retirement" matches no rows. This is correct, but a page with a category slicer will show it.

**Format:** `#,0`

### Transfers Out

**Plain English:** moves to another federal agency: a loss to the agency, not to federal service (D4).

```dax
Transfers Out =
CALCULATE ( [Separations], dim_separation_category[is_transfer_out] = TRUE () )
```

**Why written this way:** equals `[Separations] − [Separations (federal-wide)]` today, but the explicit `is_transfer_out` flag states the meaning directly and stays correct if `counts_federal_wide` ever excludes another category. It is the gap between the two separation rates, and the reason agency rankings change with the definition.

**Format:** `#,0`

### Voluntary Separation Rate

**Plain English:** quits plus voluntary retirements per 100 employees per year, including DRP exits.

```dax
Voluntary Separation Rate =
VAR AvgHC = [Average Headcount]
RETURN
    IF (
        AvgHC >= [Min Reliable Headcount],
        DIVIDE ( [Voluntary Separations], AvgHC ) * 12 / [Months in Period]
    )
```

**Why written this way:** the separation-rate template with a different numerator: D25 BLANK rule, totals divided rather than rates averaged, annualized by `12 / [Months in Period]`. No agency-view / federal-wide label is needed, because no voluntary category is a transfer out. The label that matters is DRP included or not (`kpi_definitions.md`, definition labels).

**Format:** `0.00%`

### Voluntary Separation Rate (excl. DRP)

**Plain English:** the voluntary rate without DRP exits: the underlying quit and retirement rate during the reshaping.

```dax
Voluntary Separation Rate (excl. DRP) =
VAR AvgHC = [Average Headcount]
RETURN
    IF (
        AvgHC >= [Min Reliable Headcount],
        DIVIDE ( [Voluntary Separations (excl. DRP)], AvgHC ) * 12 / [Months in Period]
    )
```

**Why written this way:**
- The DRP exclusion lives in the count measure, so the rate references it instead of repeating the `is_drp` filter: one place to change the rule.
- The denominator stays all employees. DRP participants were in headcount until they left; removing them from the numerator only, as the KPI definition does, keeps the denominator identical to the rate with DRP, so the two rates differ only by the DRP exits.

**Format:** `0.00%`

### Monthly Separation Rate (agency view)

**Plain English:** separations per 100 employees per month, not annualized. For one month, that month's separations ÷ its headcount; for a longer selection, the average monthly rate.

```dax
Monthly Separation Rate (agency view) =
VAR AvgHC = [Average Headcount]
RETURN
    IF (
        AvgHC >= [Min Reliable Headcount],
        DIVIDE ( [Separations], AvgHC ) / [Months in Period]
    )
```

**Why written this way:**
- Annualizing turns a spike month into an alarming figure (Sep 2025: 72.84%); the monthly rate shows it as 6.07% of the workforce in one month. It is also the scale JOLTS publishes, for the optional benchmark page.
- Dividing by `[Months in Period]` makes it exactly the annual rate ÷ 12 for any selection, so the two measures cannot disagree.
- D25 rule and "(agency view)" label as for every separation rate.

**Format:** `0.00%`

### Hand-checks: separations and rates

DuckDB values recomputed from `data/processed/` with the same definitions (2026-12-13).

| Check | Measure | Reference | Power BI | Result |
|---|---|---|---|---|
| FY2024 | Separations | 222,829 | 222,829 | Match |
| FY2024 | Separation Rate (agency view) | 9.76% | 9.76% | Match |
| FY2024 | Separation Rate (federal-wide) | 8.30% | 8.30% | Match |
| FY2018–FY2022 | Separations and both rates | DuckDB, e.g. FY2022 290,065 / 13.38% / 11.16% | Same | Match, all five years |
| Whole window (107 months) | Separations / agency / federal-wide | 2,270,175 / 11.75% / 10.34% | Same | Match |
| Sep 2025 (single month) | Separation Rate (agency view) | 72.84% (monthly 6.07% × 12) | 72.84% | Match; confirms annualization |
| Appalachian Regional Commission (avg headcount 5.5) | Both rates | BLANK; counts shown | BLANK; counts shown | Match; confirms D25 rule |
| FY2024 | Voluntary Separations | 137,339 | 137,339 | Match |
| FY2025 | Voluntary Separations (excl. DRP) | 164,732 | 164,732 | Match |
| FY2018–FY2024 | Voluntary with vs. excl. DRP | Equal (DRP starts Jan 2025) | Equal | Match |
| Whole window | Voluntary minus voluntary excl. DRP | 121,134 voluntary DRP exits (Stage 03: 67,904 quits + 53,230 voluntary retirements) | 1,441,903 − 1,320,769 = 121,134 | Match |
| FY2024 | Retirements / Transfers Out | 59,417 / 33,171 | 59,417 / 33,171 | Match |
| FY2025 | Voluntary Separation Rate / (excl. DRP) | 11.55% / 7.27% | 11.55% / 7.27% | Match |
| FY2018–FY2026 | All four measures, every fiscal year | DuckDB (e.g. FY2022 74,063 / 47,950 / 8.47% / 8.47%; FY2026, 11 months, 76,830 / 9,830 / 7.46% / 6.18%) | Same | Match, all 36 values |
| FY2018–FY2024 | Voluntary rate with vs. excl. DRP | Equal | Equal | Match |
| Appalachian Regional Commission (avg headcount 5.5) | Both voluntary rates | BLANK; 6 voluntary separations shown | BLANK | Match; confirms D25 rule |
| FY2024, `sep_group` = Quit | Retirements / Transfers Out | BLANK (filters intersect) | BLANK | Match |
| Single months: Oct 2017, Sep 2024, Sep 2025, Aug 2026 | Monthly Separation Rate (agency view) | 0.99% / 0.87% / 6.07% / 0.52% | Same | Match |
| FY2018–FY2026 | Monthly rate vs. agency-view annual rate ÷ 12 | Equal | Equal (e.g. FY2025 1.357%) | Match, all 9 years |
| Appalachian Regional Commission (avg headcount 5.5) | Monthly Separation Rate (agency view) | BLANK | BLANK | Match; confirms D25 rule |

Rows from Retirements onward checked 2026-12-13 with DAX queries over the MCP connection (`is_lead_in = FALSE` applied in the query, since report filters don't reach DAX queries).

## Hiring and net flow

### Accessions

**Plain English:** the number of accession actions (hires and transfers in) effective in the selected months (D18).

```dax
Accessions = SUM ( fact_accessions[accessions] )
```

**Why written this way:** the twin of Separations. Accessions are a flow, so a plain `SUM` is correct; shared dimensions reach `fact_accessions` through its own relationships.

**Format:** `#,0`

### New Hires

**Plain English:** accessions excluding transfers in: people new to federal service.

```dax
New Hires =
CALCULATE ( [Accessions], dim_accession_category[is_new_hire] = TRUE () )
```

**Why written this way:** the dimension-flag pattern. `is_new_hire` is TRUE for the three new-hire categories (competitive, excepted, SES). `counts_federal_wide` selects the same rows today, but the flag named after the measure states its meaning, as `is_transfer_out` does for Transfers Out.

**Format:** `#,0`

### Hire Rate (agency view)

**Plain English:** all accessions, including transfers in, per 100 employees per year. Pairs with Separation Rate (agency view).

```dax
Hire Rate (agency view) =
VAR AvgHC = [Average Headcount]
RETURN
    IF (
        AvgHC >= [Min Reliable Headcount],
        DIVIDE ( [Accessions], AvgHC ) * 12 / [Months in Period]
    )
```

**Why written this way:** the separation-rate template with accessions as the numerator: D25 BLANK rule, totals divided, annualized. Named to match the separation rates, because D23 pairs agency view with agency view and federal-wide with federal-wide.

**Format:** `0.00%`

### Hire Rate (federal-wide)

**Plain English:** new hires per 100 employees per year, excluding transfers in (D23). Pairs with Separation Rate (federal-wide).

```dax
Hire Rate (federal-wide) =
VAR AvgHC = [Average Headcount]
RETURN
    IF (
        AvgHC >= [Min Reliable Headcount],
        DIVIDE ( [New Hires], AvgHC ) * 12 / [Months in Period]
    )
```

**Why written this way:** identical to the agency view except the numerator. Transfers in are excluded for symmetry with the federal-wide separation rate; transfers out outnumber transfers in 1.62 to 1 (validation I16), so mixing views would overstate net hiring.

**Format:** `0.00%`

### Net Change

**Plain English:** accessions minus separations in the selected months. Positive means the workforce gained people.

```dax
Net Change = [Accessions] - [Separations]
```

**Why written this way:**
- **BLANK acts as 0 in arithmetic.** A segment with separations but no accessions returns a negative number, not BLANK; the result is BLANK only when both inputs are BLANK.
- No D25 threshold: it is a count, not a rate.
- All accessions minus all separations: the agency view. Because transfers out outnumber transfers in, it understates the government-wide gain; see Net Change (federal-wide).

**Format:** `+#,0;-#,0;0` (sign shown on gains)

### Net Change (federal-wide)

**Plain English:** people entering federal service minus people leaving it. Moves between agencies are left out on both sides.

```dax
Net Change (federal-wide) = [New Hires] - [Separations (federal-wide)]
```

**Why written this way:**
- Built only from existing measures, so each transfer rule stays in one place: `is_new_hire` on the accession side, `counts_federal_wide` on the separation side.
- **Which one to use (D4, D23):** this version for government-wide trends; Net Change (agency view) for a single agency, where a transfer does change its workforce. Transfers out outnumber transfers in (validation I16), so the agency view understates the government-wide gain by 10,000–22,000 a year (FY2024: +60,328 vs. +77,784).
- **FY2022 is the exception:** transfers in (55,398, about three times a normal year) exceeded transfers out (47,950), so the federal-wide figure is lower that year (+11,287 vs. +18,735).
- Same BLANK arithmetic as Net Change.

**Format:** `+#,0;-#,0;0`

### Hand-checks: hiring and net flow

DuckDB values recomputed from `data/processed/` with the same definitions. Power BI values from DAX queries over the MCP connection, with `is_lead_in = FALSE` applied in the query.

| Check | Measure | Reference | Power BI | Result |
|---|---|---|---|---|
| FY2024 | Accessions / New Hires | 283,157 / 267,442 | 283,157 / 267,442 | Match |
| FY2024 | Hire Rate agency view / federal-wide | 12.40% / 11.71% | 12.40% / 11.71% | Match |
| FY2025 | Net Change | −216,322 | −216,322 | Match |
| FY2018–FY2026 | All five measures, every fiscal year | DuckDB (e.g. FY2022 308,800 / 253,402 / 14.24% / 11.68% / +18,735) | Same | Match, all 45 values |
| Whole window (107 months) | Accessions / Net Change | 2,292,660 / +22,485 (2,292,660 − 2,270,175) | Same | Match |
| Appalachian Regional Commission (avg headcount 5.5) | Both hire rates; Net Change | BLANK; 8 accessions shown; −1 | BLANK; −1 | Match; confirms D25 rule and BLANK arithmetic |
| FY2018–FY2026 | Net Change (federal-wide), every fiscal year | DuckDB (e.g. FY2024 +77,784; FY2025 −206,306; FY2022 +11,287) | Same | Match, all 9 years |
| Whole window (107 months) | Net Change (federal-wide) | +126,846 (2,124,170 − 1,997,324; also the sum of the nine years) | +126,846 | Match |

Checked 2026-12-13.

## Pay

The fact tables hold no individual salaries. Each row carries `salary_sum` (total annualized adjusted basic pay of the people in the row) and `salary_n` (how many of them have a valid salary). Both cover the D16 pay population only (agencies under 5% salary redaction, values inside the D15 bounds), set when the tables are built (`sql/05_01_fact_tables.sql`). The pay population is decided per agency: no agency has some sub-agencies in and others out. In Aug 2026 it covers 879,226 employees with a valid salary, out of 2,024,832.

### Average Salary

**Plain English:** total pay divided by the number of employees with a valid salary, in the pay population. Over several months, the average per employee-month: every month's workforce counts.

```dax
Average Salary =
DIVIDE (
    SUM ( fact_headcount[salary_sum] ),
    SUM ( fact_headcount[salary_n] )
)
```

**Why written this way:**
- **Ratio of sums, not average of averages.** Rows are segments of very different sizes. Averaging each row's average would give a 3-person row the same weight as a 3,000-person row: $113,596 for FY2024 instead of $110,301.
- **`DIVIDE`, not `/`.** Agencies outside the pay population have `salary_n = 0`. `DIVIDE` returns BLANK there, so the visual shows "not measured" rather than an error or $0.
- **Not a snapshot, unlike Headcount.** Summing over months does not double-count here, because it is a weighted average: each month's people enter both the top and the bottom. Using every month keeps the workforce on the same window as the leavers it is compared with (leavers exit throughout the year). The September-only alternative would give $112,171 for FY2024: pay rises during the year.
- No `CALCULATE`: slicers reach `fact_headcount` through the relationships.
- No D25 threshold: that rule covers rates (`kpi_definitions.md`). See the open item in `PLAN.md` (Stage 07).

**Format:** `$#,0`

### Average Leaver Salary

**Plain English:** the same average for people who separated in the selected months.

```dax
Average Leaver Salary =
DIVIDE (
    SUM ( fact_separations[salary_sum] ),
    SUM ( fact_separations[salary_n] )
)
```

**Why written this way:**
- Same formula on `fact_separations`. All separations, transfers out included, per the KPI definition.
- **`dim_separation_category` filters only this side.** Slicing to "Quit" gives the average quitter's salary while Average Salary stays the whole workforce: "quitters vs. everyone", the comparison the gap needs. Shared dimensions (date, agency, grade, occupation) filter both sides, so the comparison is always on the same slice.

**Format:** `$#,0`

### Leaver vs. Workforce Salary Gap

**Plain English:** average leaver salary minus average workforce salary, same period and filters. Negative means leavers were paid less. Read it with care: the raw gap mostly reflects *who* leaves (short-tenure, lower-grade, temporary staff), not pay driving exits (`kpi_definitions.md`, Pay).

```dax
Leaver vs. Workforce Salary Gap =
VAR LeaverAvg = [Average Leaver Salary]
VAR WorkforceAvg = [Average Salary]
RETURN
    IF (
        NOT ISBLANK ( LeaverAvg ) && NOT ISBLANK ( WorkforceAvg ),
        LeaverAvg - WorkforceAvg
    )
```

**Why written this way:**
- **The BLANK guard is the point.** DAX treats BLANK as 0 in arithmetic. For Net Change that is right (no separations means zero separations). Here it is wrong: a missing average is not a $0 average. Bureau of Economic Analysis, Mar 2024 (474 employees, no separations): the plain subtraction returns −$146,681, the entire workforce salary presented as a gap. The guarded measure returns BLANK. With no else branch, `IF` returns BLANK.
- **`VAR`:** each average is computed once and reused in both the test and the subtraction.
- Built from the two measures above, so the gap cannot drift from their definitions.

**Format:** `+$#,0;-$#,0;$0`

### Hand-checks: pay

DuckDB values recomputed from `data/processed/` with the same definitions. Power BI values from DAX queries over the MCP connection; fiscal-year filters already exclude the lead-in month, and the whole-window check applies `is_lead_in = FALSE` in the query.

| Check | Measure | Reference | Power BI | Result |
|---|---|---|---|---|
| Aug 2026 | Average Salary | $118,090 | $118,090 | Match |
| FY2024 | Average Salary / Average Leaver Salary / Gap | $110,301 / $86,744 / −$23,557 | $110,301 / $86,744 / −$23,557 | Match |
| Sep 2024 | Average Salary (the snapshot alternative, for contrast) | $112,172 (DuckDB) | $112,172 | Match; confirms FY2024 uses all 12 months |
| FY2025 | Average Salary / Average Leaver Salary / Gap | $115,357 / $108,794 / −$6,563 (DuckDB) | Same | Match |
| Whole window (107 months) | Average Salary | $101,749 (DuckDB) | $101,749 | Match |
| FY2024, Quit only | Average Salary / Average Leaver Salary / Gap | $110,301 / $80,121 / −$30,180 (DuckDB) | Same | Match; separation category filters the leaver side only |
| FY2024, retirements | Average Leaver Salary | $126,788 (DuckDB) | $126,788 | Match |
| FY2024, Veterans Affairs | Average Salary / Average Leaver Salary / Gap | $105,031 / $89,754 / −$15,277 (DuckDB) | Same | Match |
| FY2024, Department of the Army (outside pay population) | All three | BLANK | BLANK | Match |
| Mar 2024, Bureau of Economic Analysis (no separations) | Average Salary / Gap | $146,681 / BLANK | $146,681 / BLANK | Match; an unguarded subtraction returns −$146,681 |

All Power BI values agree with DuckDB to full floating-point precision. Checked 2026-12-14.
