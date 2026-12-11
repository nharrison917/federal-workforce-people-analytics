-- Stage 05.02: the facts must reproduce the warehouse and Stage 04 exactly.
-- Requires 05_01, plus Stage 04 tables (rec_flow_govt, sens_rates_fy, chk_dup_by_sub).
-- Same rule/status scheme as chk_results (04_02).

-- Annual rates recomputed from the facts, same definitions as 04_03.
CREATE OR REPLACE TABLE chk_fact_rates_fy AS
WITH hc AS (
    SELECT fiscal_year(month) AS fy, count(DISTINCT month) AS n_months, sum(headcount) / count(DISTINCT month) AS avg_hc
    FROM fact_headcount WHERE month >= DATE '2017-10-01' GROUP BY 1
),
s AS (
    SELECT fiscal_year(f.month) AS fy, sum(separations) AS sep_all,
           sum(separations) FILTER (WHERE c.counts_federal_wide) AS sep_fw,
           sum(separations) FILTER (WHERE c.is_voluntary) AS sep_vol,
           sum(separations) FILTER (WHERE c.is_voluntary AND NOT f.is_drp) AS sep_vol_excl_drp
    FROM fact_separations f JOIN dim_separation_category c USING (sep_group) GROUP BY 1
),
a AS (
    SELECT fiscal_year(f.month) AS fy, sum(accessions) AS acc_all,
           sum(accessions) FILTER (WHERE c.counts_federal_wide) AS acc_fw
    FROM fact_accessions f JOIN dim_accession_category c USING (acc_group) GROUP BY 1
)
SELECT fy,
       round(100.0 * sep_all / avg_hc * 12 / n_months, 2)          AS sep_rate_agency_view,
       round(100.0 * sep_fw / avg_hc * 12 / n_months, 2)           AS sep_rate_federal_wide,
       round(100.0 * sep_vol / avg_hc * 12 / n_months, 2)          AS vol_rate,
       round(100.0 * sep_vol_excl_drp / avg_hc * 12 / n_months, 2) AS vol_rate_excl_drp,
       round(100.0 * acc_all / avg_hc * 12 / n_months, 2)          AS hire_rate_agency_view,
       round(100.0 * acc_fw / avg_hc * 12 / n_months, 2)           AS hire_rate_federal_wide
FROM hc JOIN s USING (fy) JOIN a USING (fy)
ORDER BY fy;

-- Exact-duplicate spikes in the event files, judged against the sub-agency's
-- Employment duplicate rate the same month. Cohorts hired or separated on the
-- same day in the same position look identical once redacted, so spikes here
-- are expected; this records how large they could be at most.
CREATE OR REPLACE TABLE chk_event_dup_spikes AS
WITH d AS (
    SELECT 'Separations' AS dataset, regexp_extract(filename, '_(\d{6})_', 1) AS ym, agency_subelement_code AS sub,
           count(*) AS n_rows, count(*) - count(DISTINCT hash(r)) AS dup_rows
    FROM raw_sep r GROUP BY ALL
    UNION ALL
    SELECT 'Accessions', regexp_extract(filename, '_(\d{6})_', 1), agency_subelement_code,
           count(*), count(*) - count(DISTINCT hash(r))
    FROM raw_acc r GROUP BY ALL
),
m AS (
    SELECT *, median(dup_rows) OVER (PARTITION BY dataset, sub ORDER BY ym ROWS BETWEEN 3 PRECEDING AND 3 FOLLOWING) AS local_median
    FROM d
)
SELECT m.*, m.dup_rows - m.local_median AS excess_dups,
       round(100.0 * m.dup_rows / m.n_rows, 1) AS dup_pct,
       round(100.0 * e.dup_rows / e.n_rows, 1) AS emp_dup_pct_same_month
FROM m
LEFT JOIN chk_dup_by_sub e ON e.sub = m.sub AND e.ym = m.ym
WHERE m.dup_rows - m.local_median >= 50 AND m.dup_rows - m.local_median >= 0.05 * m.n_rows
ORDER BY excess_dups DESC;

CREATE OR REPLACE TABLE chk_facts AS
WITH
emp_m AS (SELECT month, count(*) AS n, sum(CASE WHEN in_pay_population THEN salary END) AS pay FROM emp GROUP BY 1),
rem_m AS (
    SELECT ym_to_date(d.snapshot_yyyymm) AS month, count(*) AS n,
           sum(CASE WHEN coalesce(p.in_pay_population, false) THEN salary_clean(d.annualized_adjusted_basic_pay) END) AS pay
    FROM d22_removed d LEFT JOIN lkp_pay_agencies p USING (agency_code) GROUP BY 1),
fh_m AS (SELECT month, sum(headcount) AS n, sum(salary_sum) AS pay FROM fact_headcount GROUP BY 1),
fs_m AS (SELECT month, sum(separations) AS n FROM fact_separations GROUP BY 1),
fa_m AS (SELECT month, sum(accessions) AS n FROM fact_accessions GROUP BY 1),
d22 AS (
    SELECT d.snapshot_yyyymm, d.agency_subelement_code, d.expected_removed, count(r.snapshot_yyyymm) AS removed
    FROM ref_duplicate_submissions d
    LEFT JOIN d22_removed r USING (snapshot_yyyymm, agency_subelement_code)
    GROUP BY ALL),
-- every fact key must exist in its dimension
orphans AS (
    SELECT count(*) AS n FROM (
        SELECT month AS k FROM fact_headcount EXCEPT SELECT month FROM dim_date
        UNION ALL (SELECT month FROM fact_separations EXCEPT SELECT month FROM dim_date)
        UNION ALL (SELECT month FROM fact_accessions EXCEPT SELECT month FROM dim_date))
    ) ,
orphans_text AS (
    SELECT count(*) AS n FROM (
        SELECT agency_subelement_code AS k FROM fact_headcount EXCEPT SELECT agency_subelement_code FROM dim_agency
        UNION ALL (SELECT agency_subelement_code FROM fact_separations EXCEPT SELECT agency_subelement_code FROM dim_agency)
        UNION ALL (SELECT agency_subelement_code FROM fact_accessions EXCEPT SELECT agency_subelement_code FROM dim_agency)
        UNION ALL (SELECT occ_cat_code FROM fact_headcount EXCEPT SELECT occ_cat_code FROM dim_occupation_category)
        UNION ALL (SELECT occ_cat_code FROM fact_separations EXCEPT SELECT occ_cat_code FROM dim_occupation_category)
        UNION ALL (SELECT occ_cat_code FROM fact_accessions EXCEPT SELECT occ_cat_code FROM dim_occupation_category)
        UNION ALL (SELECT grade_band FROM fact_headcount EXCEPT SELECT grade_band FROM dim_grade_band)
        UNION ALL (SELECT grade_band FROM fact_separations EXCEPT SELECT grade_band FROM dim_grade_band)
        UNION ALL (SELECT grade_band FROM fact_accessions EXCEPT SELECT grade_band FROM dim_grade_band)
        UNION ALL (SELECT los_band FROM fact_headcount EXCEPT SELECT los_band FROM dim_los_band)
        UNION ALL (SELECT los_band FROM fact_separations EXCEPT SELECT los_band FROM dim_los_band)
        UNION ALL (SELECT los_band FROM fact_accessions EXCEPT SELECT los_band FROM dim_los_band)
        UNION ALL (SELECT age_band FROM fact_headcount EXCEPT SELECT age_band FROM dim_age_band)
        UNION ALL (SELECT age_band FROM fact_separations EXCEPT SELECT age_band FROM dim_age_band)
        UNION ALL (SELECT age_band FROM fact_accessions EXCEPT SELECT age_band FROM dim_age_band)
        UNION ALL (SELECT appointment_type FROM fact_headcount EXCEPT SELECT appointment_type FROM dim_appointment_type)
        UNION ALL (SELECT appointment_type FROM fact_separations EXCEPT SELECT appointment_type FROM dim_appointment_type)
        UNION ALL (SELECT appointment_type FROM fact_accessions EXCEPT SELECT appointment_type FROM dim_appointment_type)
        UNION ALL (SELECT sep_group FROM fact_separations EXCEPT SELECT sep_group FROM dim_separation_category)
        UNION ALL (SELECT acc_group FROM fact_accessions EXCEPT SELECT acc_group FROM dim_accession_category))
    ),
dim_dups AS (
    SELECT (SELECT count(*) - count(DISTINCT month) FROM dim_date)
         + (SELECT count(*) - count(DISTINCT agency_subelement_code) FROM dim_agency)
         + (SELECT count(*) - count(DISTINCT occ_cat_code) FROM dim_occupation_category)
         + (SELECT count(*) - count(DISTINCT grade_band) FROM dim_grade_band)
         + (SELECT count(*) - count(DISTINCT los_band) FROM dim_los_band)
         + (SELECT count(*) - count(DISTINCT age_band) FROM dim_age_band)
         + (SELECT count(*) - count(DISTINCT appointment_type) FROM dim_appointment_type)
         + (SELECT count(*) - count(DISTINCT sep_group) FROM dim_separation_category)
         + (SELECT count(*) - count(DISTINCT acc_group) FROM dim_accession_category) AS n
),
rate_diff AS (
    SELECT max(greatest(abs(f.sep_rate_agency_view - s.sep_rate_agency_view),
                        abs(f.sep_rate_federal_wide - s.sep_rate_federal_wide),
                        abs(f.vol_rate - s.vol_rate),
                        abs(f.vol_rate_excl_drp - s.vol_rate_excl_drp),
                        abs(f.hire_rate_agency_view - s.hire_rate_agency_view),
                        abs(f.hire_rate_federal_wide - s.hire_rate_federal_wide))) AS max_diff
    FROM chk_fact_rates_fy f JOIN sens_rates_fy s USING (fy)
    WHERE fy <= 2025   -- FY2026 holds the D22 months, so it legitimately differs
),
checks (check_id, check_name, value, rule, lim, detail) AS (
    SELECT 'F01', 'D22 rows removed match Stage 04 duplicate counts (mismatched sub-agency-months)',
           (SELECT count_if(removed <> expected_removed) FROM d22)::DOUBLE, 'eq0', NULL::DOUBLE,
           (SELECT 'removed ' || sum(removed) || ' of expected ' || sum(expected_removed) FROM d22)
    UNION ALL SELECT 'F02', 'Headcount = Employment rows - D22 removals (mismatched months)',
           (SELECT count(*) FROM emp_m e LEFT JOIN rem_m r USING (month) LEFT JOIN fh_m f USING (month)
             WHERE f.n IS DISTINCT FROM e.n - coalesce(r.n, 0)),
           'eq0', NULL, (SELECT 'months ' || count(*) || '; total headcount ' || sum(n) FROM fh_m)
    UNION ALL SELECT 'F03', 'Salary sum = pay-population salary - D22 removals (max abs monthly diff, $)',
           (SELECT round(max(abs(f.pay - (e.pay - coalesce(r.pay, 0)))), 2)
              FROM emp_m e LEFT JOIN rem_m r USING (month) LEFT JOIN fh_m f USING (month)),
           'lt', 1, 'Rounding only'
    UNION ALL SELECT 'F04', 'Separations = Stage 04 effective-month counts (mismatched months)',
           (SELECT count(*) FROM rec_flow_govt g LEFT JOIN fs_m f USING (month)
             WHERE g.month >= DATE '2017-10-01' AND coalesce(f.n, 0) <> g.sep),
           'eq0', NULL, (SELECT 'total ' || sum(n) FROM fs_m)
    UNION ALL SELECT 'F05', 'Accessions = Stage 04 effective-month counts (mismatched months)',
           (SELECT count(*) FROM rec_flow_govt g LEFT JOIN fa_m f USING (month)
             WHERE g.month >= DATE '2017-10-01' AND coalesce(f.n, 0) <> g.acc),
           'eq0', NULL, (SELECT 'total ' || sum(n) FROM fa_m)
    UNION ALL SELECT 'F06', 'Fact keys missing from a dimension', (SELECT n FROM orphans) + (SELECT n FROM orphans_text),
           'eq0', NULL, 'All 22 fact-to-dimension relationships'
    UNION ALL SELECT 'F07', 'Duplicate dimension keys', (SELECT n FROM dim_dups), 'eq0', NULL, '9 dimensions'
    UNION ALL SELECT 'F08', 'Stage 04 annual rates reproduced from facts, FY2018-FY2025 (max abs diff, points)',
           (SELECT max_diff FROM rate_diff), 'lt', 0.005, '6 rates x 8 years vs sens_rates_fy'
    UNION ALL SELECT 'F09', 'Months covered: headcount 108, separations 107, accessions 107 (mismatches)',
           (SELECT (count(*) <> 108)::INT FROM fh_m) + (SELECT (count(*) <> 107)::INT FROM fs_m)
             + (SELECT (count(*) <> 107)::INT FROM fa_m),
           'eq0', NULL, 'Sep 2017 lead-in month in headcount only'
    UNION ALL SELECT 'F10a', 'Separations: excess exact duplicates in spike sub-agency-months (% of rows)',
           (SELECT round(100.0 * coalesce(sum(excess_dups), 0) / (SELECT count(*) FROM raw_sep), 3)
              FROM chk_event_dup_spikes WHERE dataset = 'Separations'),
           'info', NULL, 'Upper bound if every spike were a duplicate submission; most are same-day cohorts or redaction background'
    UNION ALL SELECT 'F10b', 'Accessions: excess exact duplicates in spike sub-agency-months (% of rows)',
           (SELECT round(100.0 * coalesce(sum(excess_dups), 0) / (SELECT count(*) FROM raw_acc), 3)
              FROM chk_event_dup_spikes WHERE dataset = 'Accessions'),
           'info', NULL, 'Upper bound; hiring cohorts (same day, series, grade) look identical once redacted'
)
SELECT check_id, check_name, value,
       CASE rule WHEN 'eq0' THEN '= 0' WHEN 'lt' THEN '< ' || lim WHEN 'ge' THEN '>= ' || lim ELSE 'none' END AS threshold,
       CASE rule WHEN 'eq0' THEN CASE WHEN value = 0 THEN 'Pass' ELSE 'Flag' END
                 WHEN 'lt'  THEN CASE WHEN value < lim THEN 'Pass' ELSE 'Flag' END
                 WHEN 'ge'  THEN CASE WHEN value >= lim THEN 'Pass' ELSE 'Flag' END
                 ELSE 'Info' END AS status,
       detail
FROM checks
ORDER BY check_id;
