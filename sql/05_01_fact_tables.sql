-- Stage 05.01: star schema for Power BI at month grain.
--
-- Facts share one key set: month, agency_subelement_code (globally unique, so a
-- single-column key to dim_agency), occ_cat_code, grade_band, los_band,
-- age_band, appointment_type (D24).
--   fact_headcount    + headcount, salary_sum, salary_n          (Sep 2017 - Aug 2026)
--   fact_separations  + sep_group, is_drp -> separations, salary  (Oct 2017 - Aug 2026, effective month, D18)
--   fact_accessions   + acc_group -> accessions, salary           (Oct 2017 - Aug 2026, effective month, D18)
-- Salary columns cover the D16 pay population only (salary already NULL outside
-- D15 bounds), so no report measure can mix in heavily redacted agencies.
-- Flags implied by a category (voluntary, transfer, new hire) live on the
-- category dimensions, not the facts.

-- D22: duplicate submissions. Keep one copy of each identical raw row in the
-- listed sub-agency-months; the extra copies are subtracted from the facts.
-- hash(r) is the same whole-row hash Stage 04 check I03 used.
CREATE OR REPLACE TABLE ref_duplicate_submissions AS
SELECT * FROM read_csv('sql/seeds/duplicate_submissions.csv', header = true,
    columns = {'snapshot_yyyymm': 'VARCHAR', 'agency_subelement_code': 'VARCHAR',
               'expected_removed': 'INTEGER', 'source': 'VARCHAR'});

CREATE OR REPLACE TABLE d22_removed AS
WITH r AS (
    SELECT r.*, hash(r) AS rh
    FROM raw_emp r
    JOIN ref_duplicate_submissions d
      ON r.snapshot_yyyymm = d.snapshot_yyyymm AND r.agency_subelement_code = d.agency_subelement_code
)
SELECT * EXCLUDE (rh) FROM r
QUALIFY row_number() OVER (PARTITION BY rh) > 1;

CREATE OR REPLACE TABLE fact_headcount AS
WITH kept AS (
    SELECT month, agency_subelement_code, occ_cat_code, grade_band, los_band, age_band,
           appointment_type(tenure_group, schedule_group, grade_band) AS appointment_type,
           1 AS n,
           CASE WHEN in_pay_population THEN salary END AS pay_salary,
           (in_pay_population AND salary IS NOT NULL)::INTEGER AS pay_n
    FROM emp
),
removed AS (   -- same rules as 03_04, applied to the raw duplicate rows, signed negative
    SELECT ym_to_date(d.snapshot_yyyymm) AS month,
           d.agency_subelement_code,
           occ_cat_clean(d.occupational_category_code) AS occ_cat_code,
           grade_band(d.pay_plan_code, d.grade) AS grade_band,
           los_band(try_cast(d.length_of_service_years AS DOUBLE)) AS los_band,
           age_band(d.age_bracket) AS age_band,
           appointment_type(tenure_group(d.tenure), schedule_group(d.work_schedule),
                            grade_band(d.pay_plan_code, d.grade)) AS appointment_type,
           -1 AS n,
           CASE WHEN coalesce(p.in_pay_population, false)
                THEN -salary_clean(d.annualized_adjusted_basic_pay) END AS pay_salary,
           -(coalesce(p.in_pay_population, false)
             AND salary_clean(d.annualized_adjusted_basic_pay) IS NOT NULL)::INTEGER AS pay_n
    FROM d22_removed d
    LEFT JOIN lkp_pay_agencies p USING (agency_code)
)
SELECT month, agency_subelement_code, occ_cat_code, grade_band, los_band, age_band, appointment_type,
       sum(n)::INTEGER                AS headcount,
       round(sum(pay_salary), 2)      AS salary_sum,
       sum(pay_n)::INTEGER            AS salary_n
FROM (SELECT * FROM kept UNION ALL BY NAME SELECT * FROM removed)
GROUP BY ALL
HAVING sum(n) > 0
ORDER BY ALL;

CREATE OR REPLACE TABLE fact_separations AS
SELECT event_month AS month, agency_subelement_code, occ_cat_code, grade_band, los_band, age_band,
       appointment_type(tenure_group, schedule_group, grade_band) AS appointment_type,
       sep_group, is_drp,
       count(*)::INTEGER                                              AS separations,
       round(sum(CASE WHEN in_pay_population THEN salary END), 2)     AS salary_sum,
       count(CASE WHEN in_pay_population THEN salary END)::INTEGER    AS salary_n
FROM sep
WHERE in_window
GROUP BY ALL
ORDER BY ALL;

CREATE OR REPLACE TABLE fact_accessions AS
SELECT event_month AS month, agency_subelement_code, occ_cat_code, grade_band, los_band, age_band,
       appointment_type(tenure_group, schedule_group, grade_band) AS appointment_type,
       acc_group,
       count(*)::INTEGER                                              AS accessions,
       round(sum(CASE WHEN in_pay_population THEN salary END), 2)     AS salary_sum,
       count(CASE WHEN in_pay_population THEN salary END)::INTEGER    AS salary_n
FROM acc
WHERE in_window
GROUP BY ALL
ORDER BY ALL;

-- ---------------------------------------------------------------- dimensions

-- One row per snapshot month. Sep 2017 is a lead-in month: present only so Oct
-- 2017 has a prior month; report pages filter it out.
CREATE OR REPLACE TABLE dim_date AS
SELECT month,
       year(month)                                   AS year,
       month(month)                                  AS month_num,
       strftime(month, '%b %Y')                      AS month_label,
       fiscal_year(month)                            AS fiscal_year,
       'FY' || fiscal_year(month)                    AS fiscal_year_label,
       (month(month) + 2) % 12 + 1                   AS fiscal_month,      -- Oct = 1
       period_of(month)                              AS period,
       CASE period_of(month) WHEN 'Baseline' THEN 1 WHEN 'Reshaping' THEN 2 ELSE 3 END AS period_sort,
       is_provisional(month)                         AS is_provisional,
       month < DATE '2017-10-01'                     AS is_lead_in
FROM (SELECT DISTINCT month FROM emp)
ORDER BY month;

-- Sub-agencies from all three tables (two codes appear only in event files).
-- Names: latest seen in Employment, else latest seen in the event files.
CREATE OR REPLACE TABLE dim_agency AS
WITH subs AS (
    SELECT agency_subelement_code FROM emp
    UNION SELECT agency_subelement_code FROM sep
    UNION SELECT agency_subelement_code FROM acc
),
ev AS (
    SELECT agency_subelement_code,
           arg_max(agency_code, filename) AS agency_code, arg_max(department, filename) AS department,
           arg_max(agency, filename) AS agency, arg_max(agency_subelement, filename) AS agency_subelement
    FROM (SELECT agency_subelement_code, agency_code, department, agency, agency_subelement, filename FROM raw_sep
          UNION ALL
          SELECT agency_subelement_code, agency_code, department, agency, agency_subelement, filename FROM raw_acc)
    GROUP BY 1
)
SELECT s.agency_subelement_code,
       coalesce(r.agency_code, ev.agency_code)               AS agency_code,
       coalesce(r.department, ev.department)                 AS department,
       coalesce(r.agency, ev.agency)                         AS agency,
       coalesce(r.agency_subelement, ev.agency_subelement)   AS agency_subelement,
       coalesce(p.in_pay_population, false)                  AS in_pay_population,
       round(p.salary_redaction_share, 4)                    AS agency_salary_redaction_share
FROM subs s
LEFT JOIN ref_agency r USING (agency_subelement_code)
LEFT JOIN ev USING (agency_subelement_code)
LEFT JOIN lkp_pay_agencies p ON p.agency_code = coalesce(r.agency_code, ev.agency_code)
ORDER BY 2, 1;

CREATE OR REPLACE TABLE dim_occupation_category AS
SELECT code AS occ_cat_code, occ_cat_label(code) AS occ_cat, sort
FROM (VALUES ('P', 1), ('A', 2), ('T', 3), ('C', 4), ('O', 5), ('B', 6), ('U', 9)) v(code, sort);

CREATE OR REPLACE TABLE dim_grade_band AS
SELECT * FROM (VALUES
    ('GS 01-08', 1), ('GS 09-12', 2), ('GS 13-15', 3), ('Senior (SES/SL/ST/EX)', 4),
    ('Federal Wage System', 5), ('Other pay plan', 6), ('Unknown', 9)) v(grade_band, sort);

CREATE OR REPLACE TABLE dim_los_band AS
SELECT b AS los_band, los_band_order(b) AS sort
FROM (VALUES ('< 1'), ('1-2'), ('3-5'), ('6-10'), ('11-20'), ('21+'), ('Unknown')) v(b);

CREATE OR REPLACE TABLE dim_age_band AS
SELECT * FROM (VALUES
    ('Under 30', 1), ('30-39', 2), ('40-49', 3), ('50-54', 4), ('55-59', 5),
    ('60-64', 6), ('65+', 7), ('Unknown', 9)) v(age_band, sort);

CREATE OR REPLACE TABLE dim_appointment_type AS
SELECT * FROM (VALUES
    ('Permanent', 1), ('Term / temporary', 2), ('Seasonal / intermittent', 3), ('Unknown', 9)) v(appointment_type, sort);

-- D4 / D5: flags per category. counts_federal_wide = the separation also leaves
-- federal service (D4 federal-wide view excludes transfers out).
CREATE OR REPLACE TABLE dim_separation_category AS
SELECT sep_group, is_voluntary, is_transfer_out,
       sep_group LIKE 'Retirement%'  AS is_retirement,
       NOT is_transfer_out           AS counts_federal_wide,
       min(sort_order)               AS sort
FROM map_separation_category
GROUP BY ALL
ORDER BY sort;

-- D23: the federal-wide view excludes transfers in from hires.
CREATE OR REPLACE TABLE dim_accession_category AS
SELECT acc_group, is_new_hire,
       NOT is_new_hire               AS is_transfer_in,
       is_new_hire                   AS counts_federal_wide,
       min(sort_order)               AS sort
FROM map_accession_category
GROUP BY ALL
ORDER BY sort;
