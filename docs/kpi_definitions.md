# KPI Definitions

One definition per KPI, the reason for it, and the number it must produce. The Power BI measures in Stage 07 implement these definitions. Each measure is hand-checked against the reference values here, which `src/05_aggregate.py` computes directly from the exported tables (`reports/aggregate/kpi_reference_values.csv`).

Where the choice of definition changes the answer, the alternatives and their size are shown, with evidence from Stage 04 (`docs/validation_log.md`).

## Conventions that apply to every KPI

| Convention | Rule | Why |
|---|---|---|
| **Population** | Federal civilian employees in pay status on the last day of the month, as published in OPM's Federal Workforce Data (Employment files). | This is OPM's own headcount definition. Our row count matches OPM's published figures exactly (validation E1, E4). |
| **Event timing** | Separations and accessions count in the month their personnel action takes **effect** (D18), not the month OPM processed them. | OPM's Table Builder uses effective dates (E4). File month misdates late-reported actions, which are 6% of separations. |
| **Average headcount** | Mean of the month-end headcounts of the months in the selected period. | Uses only months in the selection, so any slicer combination works. The alternative, averaging the opening and closing headcounts each month, differs by under 3% of the rate even in Oct 2025, the largest shock month. |
| **Annual rate** | Events in the period ÷ average headcount × 100 × 12 ÷ months in the period. | Puts a month, a quarter, and a fiscal year on the same scale. FY2026 has 11 months (Oct 2025 – Aug 2026). |
| **Fiscal year** | Federal fiscal year: FY2025 = Oct 2024 – Sep 2025. | Federal reporting convention. |
| **Periods** | Baseline Oct 2017 – Dec 2024, Reshaping Jan 2025 – Apr 2026, After May – Aug 2026 (D19). | Separates the 2025 workforce reshaping from normal turnover. |
| **Provisional months** | Jun – Aug 2026 are provisional (D18) and are labeled as such. | Late reports still arrive and revisions still remove cancelled actions. Expect changes of 0.0–0.3% (E4). |
| **Lead-in month** | Sep 2017 headcount is loaded only so Oct 2017 has a prior month. It is excluded from every KPI. | Analysis window starts Oct 2017 (D2). |
| **Occupational category** | Current OPM coding in every month and table (D26): the category OPM assigns today to each series, pay plan, and grade. | OPM re-coded about 690 combinations in Oct 2024 and series 1101 in Mar–Apr 2025. Using one coding keeps trends free of artificial steps and keeps separations and headcount on the same labels. 2017–2024 occupation figures won't match OPM tables published at the time. |
| **Salary population** | Salary KPIs use the 117 agencies with under 5% salary redaction (D16), with values outside $15,000–$600,000 removed (D15). | Redaction follows national-security and law-enforcement roles, so averaging what remains in redacted agencies would bias pay. Enforced when the tables are built, not left to the report. |

## Workforce size

| KPI | Definition | Reference value |
|---|---|---|
| **Headcount** | Employees in pay status at month end. For a multi-month selection, the last month in the selection. | Aug 2026: **2,024,832**; Sep 2024: **2,313,216** |
| **Average headcount** | See conventions. | FY2024: **2,283,963** |
| **Headcount change** | Headcount at the end of the period − headcount at the end of the prior period. | — |
| **Net change, agency view** | Accessions − separations in the period, transfers included. Default for agency views: a transfer changes the agency's workforce. | FY2025: **−216,322** |
| **Net change, federal-wide** | New hires − separations excluding transfers out, in the period. Default for government-wide trends: a move between agencies is not a gain or loss to federal service (D4, D23). | FY2024: **+77,784** (agency view +60,328); FY2025: **−206,306** |

**Headcount change is not net change.** OPM's dashboard headline "−259,397 since January 20, 2025" is a net-change figure. Headcount fell about 284K over the same span (E3). The difference is headcount movement without a personnel action: unpaid seasonal and school-year staff, cancelled actions, reporting artifacts (validation check 1). The report labels which one each visual shows.

## Attrition

| KPI | Definition | Reference value |
|---|---|---|
| **Separations** | All separation actions effective in the period. | FY2024: **222,829** |
| **Voluntary separations** | Quits + voluntary retirements (D5). | FY2024: **137,339** |
| **Voluntary separations excl. DRP** | Voluntary separations without the Deferred Resignation Program flag. | FY2025: **164,732** |
| **Retirements** | Voluntary, early-out, and other retirements. | FY2024: **59,417** |
| **Transfers out** | Moves to another federal agency. | FY2024: **33,171** |
| **Separation rate, agency view** | All separations ÷ average headcount, annualized. Default for agency comparisons. | FY2024: **9.76%** |
| **Separation rate, federal-wide** | Separations excluding transfers out ÷ average headcount, annualized. Default for government-wide trends. | FY2024: **8.30%** |
| **Voluntary separation rate** | Voluntary separations ÷ average headcount, annualized. | FY2025: **11.55%** |
| **Voluntary separation rate excl. DRP** | As above, without DRP exits. | FY2025: **7.27%** |
| **Monthly separation rate** | Separations in the month ÷ that month's headcount (not annualized). | Sep 2025: **6.07%** (annualized 72.84%) |

### Competing definitions, reconciled

**Transfers out (D4).** A transfer out is a loss to the agency but not to the federal government.
- *Agency view* (includes transfers): used for any agency or sub-agency comparison, because the agency has to replace the person.
- *Federal-wide* (excludes transfers): used for government-wide trends. Otherwise every move between agencies would count as attrition.
- Size of the choice: 0.5–2.2 points government-wide, but it **reorders agency rankings** (FY2024 rank correlation 0.79; OPM falls from 18th to 37th because 44% of its exits are transfers). Every agency ranking states its definition.

**DRP inside voluntary attrition (D5).** OPM codes Deferred Resignation Program exits as ordinary quits and retirements, so "voluntary" includes the 139,960 DRP exits in the window (Jan 2025 onward). Both versions are reported. DRP adds 4.3 points to FY2025 voluntary attrition; without it, FY2025 (7.27%) sits close to FY2021 (7.19%) and below the FY2022 quit-wave peak (8.47%).

**Timing around month-end exits.** A separation effective Sep 30 counts in September's separations, but the person is still in September's month-end headcount and leaves the October snapshot. During the Sep 2025 DRP wave, separations peak in September and headcount drops in October (validation check 1). This is a property of the source data, not an error. Visuals that pair the two carry a note.

## Hiring

| KPI | Definition | Reference value |
|---|---|---|
| **Accessions** | All accession actions effective in the period. | FY2024: **283,157** |
| **New hires** | Accessions excluding transfers in. | FY2024: **267,442** |
| **Hire rate, agency view** | Accessions ÷ average headcount, annualized. | FY2024: **12.40%** |
| **Hire rate, federal-wide** | New hires (excluding transfers in) ÷ average headcount, annualized (D23). | FY2024: **11.71%** |

**Why transfers in are excluded in the federal-wide view (D23):** for symmetry with the federal-wide separation rate. The two don't cancel out in the data: transfers out outnumber transfers in 1.62 to 1, probably because moves to employers outside FWD coverage have no matching accession (validation I16). So mixing an agency-view hire rate with a federal-wide separation rate would overstate net hiring.

## Pay

| KPI | Definition | Reference value |
|---|---|---|
| **Average salary** | Sum of annualized adjusted basic pay ÷ employees with a valid salary, salary population only. Over several months, a weighted average of employee-months. | Aug 2026: **$118,090** |
| **Average leaver salary** | The same for separations in the period. | FY2024: **$86,744** |
| **Leaver vs. workforce salary gap** | Average leaver salary − average workforce salary over the same period and filters. | FY2024: **−$23,557** |

**Read the gap with care.** The raw gap mostly reflects *who* leaves: separations are concentrated in short-tenure, lower-grade, and temporary staff, who are paid less. It is not evidence that pay drives exits. Stage 06 compares leaver and workforce pay *within* grade band and occupational category, and stays descriptive.

## Display rules

- **Provisional months** (Jun – Aug 2026) are visibly marked on time-series visuals.
- **Period shading** (Baseline, Reshaping, After) on trend visuals.
- **Definition labels:** any separation rate, hire rate, or net change states agency view or federal-wide, and voluntary rates state whether DRP is included.
- **Small groups (D25):** rate KPIs return blank when the average headcount in the current filter is under 30, because a rate on a handful of people swings wildly from one or two exits. Counts are always shown. Nothing is suppressed in the underlying tables: the source is public at record level, and suppression would stop totals adding up to the validated figures. The Data Notes page states this rule.
