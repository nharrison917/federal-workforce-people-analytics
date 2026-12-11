-- Stage 03.03: lookups derived from the data.

-- D21: occupational category lookup for separations, which lost the field from
-- 2024-06. Majority category per (series, pay plan, grade) across all Employment
-- months. Backtest agreement on records with a known category: 99.43%.
CREATE OR REPLACE TABLE lkp_occ_category AS
WITH counts AS (
    SELECT occupational_series_code AS series, pay_plan_code, grade,
           occupational_category_code AS occ_cat_code, count(*) AS n
    FROM raw_emp
    WHERE occupational_category_code IN ('P', 'A', 'T', 'C', 'O', 'B')
    GROUP BY ALL
)
SELECT series, pay_plan_code, grade, occ_cat_code, n,
       n / sum(n) OVER (PARTITION BY series, pay_plan_code, grade) AS share
FROM counts
QUALIFY row_number() OVER (PARTITION BY series, pay_plan_code, grade ORDER BY n DESC, occ_cat_code) = 1;

-- D26: current occupational coding. Majority category per (series, pay plan,
-- grade) in Employment from May 2025, after OPM's last re-coding (Oct 2024 and
-- Mar-Apr 2025; no other re-coding in the window). Applied to every row of
-- emp, sep and acc in 03_04 so that headcount and events share one coding in
-- every month. In this period the category is fully determined by (series, pay plan,
-- grade): 0 of 33.6M employee-months differ from the majority.
CREATE OR REPLACE TABLE lkp_occ_category_current AS
WITH counts AS (
    SELECT occupational_series_code AS series, pay_plan_code, grade,
           occupational_category_code AS occ_cat_code, count(*) AS n
    FROM raw_emp
    WHERE occupational_category_code IN ('P', 'A', 'T', 'C', 'O', 'B')
      AND ym_to_date(snapshot_yyyymm) >= DATE '2025-05-01'
    GROUP BY ALL
)
SELECT series, pay_plan_code, grade, occ_cat_code, n,
       n / sum(n) OVER (PARTITION BY series, pay_plan_code, grade) AS share
FROM counts
QUALIFY row_number() OVER (PARTITION BY series, pay_plan_code, grade ORDER BY n DESC, occ_cat_code) = 1;

-- D16: pay-analysis population = agencies with < 5% salary redaction across
-- all Employment months in the window.
CREATE OR REPLACE TABLE lkp_pay_agencies AS
SELECT agency_code, count(*) AS employee_months,
       avg((upper(annualized_adjusted_basic_pay) LIKE '%REDACT%')::INT) AS salary_redaction_share,
       salary_redaction_share < 0.05 AS in_pay_population
FROM raw_emp GROUP BY 1;

-- Agency and sub-agency names: latest name observed for each code.
CREATE OR REPLACE TABLE ref_agency AS
SELECT agency_code, agency_subelement_code,
       arg_max(department_code, snapshot_yyyymm) AS department_code,
       arg_max(department, snapshot_yyyymm) AS department,
       arg_max(agency, snapshot_yyyymm) AS agency,
       arg_max(agency_subelement, snapshot_yyyymm) AS agency_subelement,
       min(snapshot_yyyymm) AS first_ym, max(snapshot_yyyymm) AS last_ym
FROM raw_emp GROUP BY 1, 2;
