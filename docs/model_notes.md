# Model notes: Stage 06 (2026-12-11)

Build: `python src/06_model.py` (~160 s). Needs the Stage 05 Parquet tables. The tenure curve also needs the Stage 03 warehouse; without it, the committed `model_tenure_curve.csv` is reused.

Outputs:
- `data/processed/model_*.csv`: rate ratios, Reshaping observed vs. expected, tenure curve, pay gap summary and segments. These feed the Stage 07 Pay and Retention page.
- `reports/model/`: four Plotly charts (HTML), three PNG exports for the README, and `model_summary.txt` with every table printed during the run.
- `models/`: model metadata as JSON (committed) and fitted statsmodels results as pickles (gitignored; ~10 MB, bound to the library version, rebuilt by the script).

**Language rule.** Every result here is an association between segment characteristics and separation rates. None is a cause. There is no person identifier (Stage 00 gate), so nothing follows an individual.

---

## 1. Question and design

*Which employee characteristics are associated with higher separation rates, holding the others fixed? And how far did the 2025 reshaping depart from those patterns?*

**Unit of analysis.** One cell per fiscal year × agency × length-of-service band × grade band × occupational category × age band × appointment type, built from the Stage 05 fact tables.
- **Exposure:** person-years, the sum of monthly headcount divided by 12.
- **Outcome:** the number of separations whose effective month falls in the cell.

A count model with log(person-years) as the offset estimates separation *rates*, so each coefficient is a rate ratio.

| | Baseline | Reshaping |
|---|---|---|
| Months | Oct 2017 – Dec 2024 (87) | Jan 2025 – Apr 2026 (16) |
| Cells | 281,697 | 36,077 |
| Person-years | 15.75M | 2.88M |
| Separations used (federal-wide) | 1,500,926 | 418,227 |
| Dropped: unknown band | 8,242 | 13,771 |
| Dropped: no matching headcount | 1,706 | 538 |
| Dropped share | 0.66% | 3.31% |

**Outcomes** (definitions from `docs/kpi_definitions.md`):
- **Voluntary:** quits plus voluntary retirements, DRP exits included (D5).
- **All, federal-wide:** every separation except transfers to another agency (D23). A transfer is a move within the government, not a loss to it.

**Predictors and reference levels.** Each reference is the most common level of its factor, or a natural middle, so the ratios read as "compared with a typical employee".

| Factor | Reference |
|---|---|
| Length of service | 6–10 years |
| Grade band | GS 09–12 |
| Occupational category (current OPM coding, D26) | Administrative |
| Age band | 40–49 |
| Appointment type | Permanent |
| Agency | VA (largest, 428K average headcount) |
| Fiscal year (Baseline only) | FY2019 (last pre-COVID year) |

**Agency control.** The 40 agencies with an average Baseline headcount of at least 1,000 each get their own term. The remaining small agencies share one "Other" level. This keeps the design matrix manageable without losing the large agencies' rate differences.

**Year control (D20).** The Baseline model has fiscal-year fixed effects, so segment ratios don't absorb COVID or the 2022 quit wave. FY2025 in the Baseline covers Oct–Dec 2024 only. The Reshaping model has no year term. Its 16 months are pooled into one cell per segment, because splitting them across FY2025 and FY2026 would leave segments with exits in one year but no exposure there.

## 2. Method

1. **Poisson GLM** with log(person-years) offset.
2. **Overdispersion checks:** Pearson χ²/df, and the Cameron–Trivedi auxiliary regression of ((y − μ)² − y)/μ on μ.
3. **Negative binomial (NB2)**, variance μ + αμ², with α estimated by maximum likelihood (`statsmodels` `NegativeBinomial`, BFGS, started from the Poisson coefficients).
4. **Agency-clustered standard errors** (137 agency codes, the real codes, not the pooled "Other"). Cells in the same agency share management, budget, and policy shocks, so their errors are correlated. Clustering widens the CIs to reflect that.
5. **Rate ratios** = exp(coefficient), with 95% CIs.

**Why there is no train/test split (D14).** The model is inferential. The out-of-sample test is the Reshaping comparison: the Baseline model predicts Reshaping exits, and the gap between observed and predicted is the result.

### Diagnostics

| Model | α (NB2) | Poisson dispersion | Cameron–Trivedi t | NB Pearson dispersion | AIC Poisson → NB |
|---|---|---|---|---|---|
| Voluntary, Baseline | 0.510 | 4.12 | 17.3 | 2.30 | 892,239 → 608,651 |
| Voluntary, Reshaping | 0.407 | 4.96 | 36.2 | 2.02 | 177,301 → 115,950 |
| All, Baseline | 0.564 | 6.10 | 7.2 | 2.68 | 1,190,714 → 718,010 |
| All, Reshaping | 0.433 | 6.04 | 51.5 | 1.73 | 225,150 → 136,301 |

All four models converged. Poisson is overdispersed by every measure, and NB2 cuts AIC by 32–40%. NB2 leaves a dispersion of 1.7–2.7, so the CIs come from clustered errors rather than the model-based variance.

### 2.1 A data issue this stage found and fixed (D26)

The first model run produced an implausible result. During the reshaping, almost every group left at about twice the rate Baseline patterns predicted, but Clerical staff showed **0.79×**: fewer exits than expected. The cause was upstream:
- **OPM changed the coding.** In October 2024 it moved about 690 (series, pay plan, grade) combinations between occupational categories: Clerical gained 140,690 people in one month and Technical lost 139,345. In March–April 2025 it moved series 1101 again. Nobody changed jobs; only the labels changed.
- **Our two sources disagreed.** Headcount carries OPM's new labels. The separations occupational category, missing since June 2024, was filled by the D21 lookup, which took the majority category across *all* months, so it carried the old labels.
- **The result was a false collapse.** From FY2025, the clerical separation rate appeared to drop from ~22% to 6–9%, and the technical rate rose.

The Stage 04 and Stage 05 checks all test totals, which were correct, so none of them could see this. **D26** fixes it at the source (Stage 03). Every row in all three tables gets the current OPM coding: the majority category per (series, pay plan, grade) from May 2025. OPM's original value is kept as `occ_cat_reported`.
- 6.4% of employee-months were re-coded (check I17).
- The re-coding steps fell from 141% to 1.21% (check I18).
- All totals, Stage 04 checks, and Stage 05 KPI reference values are unchanged.

A side effect: cells with exits but no matching headcount fell from 5,509 to 538 separations in the Reshaping period, and model fit improved sharply (Reshaping Poisson dispersion 37 → 5). Many of those "unmatched" exits had simply carried a different label from their headcount.

## 3. Results

### 3.1 Who leaves: Baseline rate ratios

Voluntary separations, Baseline, with agency and year controls (`reports/model/forest_rate_ratios.html`):

| Characteristic | Rate ratio [95% CI] | Reading |
|---|---|---|
| Length of service < 1 year | 2.22 [1.89–2.61] | First-year employees leave at about twice the rate of 6–10-year staff of the same age and grade |
| Length of service 1–2 years | 1.47 [1.38–1.57] | |
| Length of service 11–20 years | 0.88 [0.80–0.97] | The most stable tenure band |
| Length of service 21+ years | 1.63 [1.42–1.87] | Retirement eligibility, beyond what age explains |
| Age under 30 | 2.02 [1.92–2.11] | |
| Age 60–64 | 2.87 [2.64–3.12] | |
| Age 65+ | 4.80 [4.38–5.26] | |
| GS 01–08 | 1.45 [1.37–1.54] | |
| GS 13–15 | 0.93 [0.88–0.98] | |
| Senior (SES/SL/ST/EX) | 2.07 [1.85–2.31] | High executive turnover |
| Term / temporary appointment | 2.04 [1.79–2.33] | |
| Other white collar (vs. administrative) | 1.77 [1.58–1.99] | |
| Blue collar | 1.49 [1.28–1.74] | |
| Technical | 1.23 [1.10–1.37] | |
| Clerical | 1.17 [1.07–1.27] | |
| Professional | 0.96 [0.90–1.02] | No clear difference |

The **all-separations** model tells the same story, with one difference: term and temporary staff reach 3.71 and seasonal staff 2.59, because expired appointments count there.

**Year effects** (voluntary, vs. FY2019): FY2020 0.85 (COVID-era drop in exits), FY2022 1.19 (quit wave), FY2024 0.85. The Baseline ends on its lowest rate year.

### 3.2 How the pattern shifted in the Reshaping period

The same model fitted to Jan 2025 – Apr 2026:
- **The grade gradient flips.** GS 13–15 moves from 0.93 to 1.19 (voluntary) and from 0.89 to 1.18 (all). In the Baseline, senior grades were the stable ones. In the Reshaping period, they left at a higher rate than mid-grades.
- **The age gradient flattens.** 65+ falls from 4.80 to 3.32 and 60–64 from 2.87 to 2.19. Younger and mid-career staff left at rates closer to those of older staff.
- **Occupation ratios move below 1:** blue collar 1.49 → 0.74, technical 1.23 → 0.82, clerical 1.17 → 1.00. This is a reference-group effect. The ratios are relative to administrative staff, whose exits surged the most (2.69× expected, below), so everyone else looks lower by comparison. The observed-vs-expected table is the absolute view.

### 3.3 Reshaping exits vs. what Baseline patterns predict

The expected count for each cell is the Baseline model applied to the Reshaping cell's person-years, at FY2024 year rates.

| | Voluntary | All (federal-wide) |
|---|---|---|
| Observed / expected | **2.11** | **2.18** |
| Excluding DRP exits | 1.32 | 1.48 |

- **DRP explains most of the excess, but not all of it:** about 70% of the voluntary excess and 60% of the federal-wide excess. Even without DRP, exits ran 32–48% above Baseline patterns.
- **By occupation** (voluntary), the excess falls on office work: Administrative 2.69, Professional 2.45, Clerical 1.93, Technical 1.65. Blue collar (1.20) and Other white collar (1.04; mostly Border Patrol, correctional officers, police, and firefighters) stayed close to Baseline. This is consistent with the reported exemptions of public-safety roles from DRP; we haven't verified those exemptions.
- **By age** (voluntary), the excess peaks at 60–64 (2.54) and is smallest under 30 (1.63).
- **By length of service** (all, excluding DRP), the first year shows a large non-DRP excess (1.70). This is consistent with the publicly reported probationary terminations of early 2025, which OPM has not confirmed. The 21+ band shows 1.73, mostly retirements.
- **Sensitivity to the reference year.** FY2024 was the lowest Baseline year. Because the year effect multiplies every prediction by the same factor, re-basing to FY2019 rates scales every ratio by 0.848 (voluntary) or 0.834 (all). Voluntary becomes 1.79 (1.12 excluding DRP), and all becomes 1.82 (1.23). The direction holds either way. The non-DRP voluntary excess is the figure most sensitive to this choice.

### 3.4 Tenure curve: when permanent employees leave

The tenure curve uses single years of service (not bands), Baseline, permanent appointments, read directly from the warehouse (`reports/model/tenure_curve.html`):
- **Quits** fall steadily: 11.8% a year at year 0, 7.8% at year 1, 4.1% at year 5, 2.1% at year 10, under 1% after year 20.
- **Retirements** overtake quits at about year 10. They jump at **year 20 (7.9%)** and **year 30 (14.1%)**, service thresholds tied to retirement eligibility (for example, age 60 with 20 years, or minimum retirement age with 30). The service-length bands in the rate model blur these steps; the curve shows them.
- At 40+ years, the annual retirement rate is 28.6%.

### 3.5 Pay and retention (descriptive)

Leaver vs. workforce average salary, Baseline, pay-population agencies only (D16) (`reports/model/pay_gap.html`):

| | Voluntary leavers | All leavers (federal-wide) |
|---|---|---|
| Raw gap | −$13,733 | −$25,805 |
| Within grade band × occupation | −$3,064 | −$9,402 |
| Within grade × occupation × length of service | −$2,226 | −$6,231 |

Most of the raw gap is composition: leavers are concentrated in lower grades and earlier tenure. Within the same grade, occupation, and tenure band, voluntary leavers earn about $2,200 less than the people who stay. This is consistent with lower-paid staff within a band being more likely to leave, or with leavers being earlier in their step progression. The data can't separate the two, and none of this says pay causes exits.

Each within-segment gap is a leaver-weighted average of segment gaps, so it describes a typical leaver. Segment detail is in `model_pay_gap_segments.csv`.

## 4. Modeling choices

| Choice | Alternative considered | Why |
|---|---|---|
| NB2 with MLE α | Poisson; quasi-Poisson | Overdispersion confirmed (§2). NB2 gives a proper likelihood for AIC comparison. Its variance grows with μ², so very large cells carry less weight than under Poisson, which suits cells that range from a handful of people to tens of thousands. |
| Agency-clustered SEs | Model-based SEs | Residual dispersion of 1.7–2.7 after NB2, and agency-level shocks shared across cells. |
| Agencies with ≥1,000 average headcount get their own term; the rest are pooled | All 137 agency codes; no agency term | Small agencies add parameters with near-empty cells. Dropping the agency term would let agency mix leak into the occupation and grade ratios. |
| Reshaping pooled over its 16 months, no year term | FY2025 and FY2026 cells | The model has no year term, so a year split adds nothing, and it would leave some segments with exits in one year but no exposure there. |
| Expected values at FY2024 rates | FY2019 reference; average Baseline year | FY2024 is the most recent full year before the shock. §3.3 shows the FY2019 alternative. |
| Unknown-band cells dropped | Keep "Unknown" as a level | Unknown cells have exits but almost no matching headcount (limitation 1), so a rate for them would be meaningless. |
| Tenure curve by single year of service | Bands only | The bands hide the year-20 and year-30 retirement steps. |

## 5. Limitations

1. **Separations with blank grade from 2024.** Some separation records from 2024 carry a blank pay plan and grade: 0.93% of 2024 separations, 2.89% in 2025, and 1.32% in 2026, against about 0.01% before. Employment has almost none, so these exits can't be matched to an exposure cell and are dropped. This is likely the same upstream change that removed the separations occupational category in June 2024 (Stage 02). The rate model drops 0.66% of Baseline and 3.31% of Reshaping separations in all. Observed counts in §3.3 are therefore understated, and the Reshaping excess is **conservative by about 3%**.
2. **Segment rates, not individuals.** There is no person identifier, so the model describes segments. It can't tell whether a segment's rate comes from many people with a small risk each or a few with a high risk. It also can't follow anyone across agencies.
3. **Correlated predictors.** Length of service and age move together. Each ratio holds the others fixed, so "21+ years: 1.63" means relative to 6–10-year staff *of the same age band*. Read the two factors together, not as independent effects.
4. **Retirement eligibility is not modeled directly.** Eligibility depends on age and service jointly. The banded model approximates it; the tenure curve shows the steps the bands blur.
5. **Remaining overdispersion.** NB2 leaves a Pearson dispersion of 1.7–2.7. Clustered SEs handle inference, but point estimates for small segments are noisy, and a richer model (random effects by agency) might fit better.
6. **Reshaping data are still being revised.** Stage 02 found that revisions remove 2–29% of 2025–26 event records between file versions. Reshaping counts reflect the current versions and may move.
7. **Expected values depend on the reference year.** See §3.3: the voluntary excess excluding DRP ranges from 1.12 to 1.32 between FY2019 and FY2024 rates.
8. **Occupational categories use the current OPM coding (D26), not the coding as filed.** Occupation figures for 2017–2024 will not match occupation tables OPM published at the time. From May 2025 the reported category is fully determined by series, pay plan, and grade (0 of 33.6M employee-months differ), so the lookup reproduces OPM's current coding exactly. Most separations from June 2024 (81–87%) have no reported category; they get the category of their series, pay plan, and grade, like every other row.
9. **Pay analysis excludes heavily redacted agencies.** Defense, DHS, DOJ, and others fall outside D16, so the pay gap describes 43.9% of the Baseline workforce. It can't be generalized to national-security and law-enforcement roles.
10. **DRP is identified only where flagged.** Exits linked to the reshaping but not flagged as DRP (reductions in force, probationary terminations, deferred retirements outside DRP) remain in the "excluding DRP" figures.

## 6. Not done

- **JOLTS benchmark** (optional in the plan): not done in this stage. JOLTS is a survey estimate on its own coverage and definitions, so a comparison needs care to align bases. It can be added in Stage 08 if time allows.
