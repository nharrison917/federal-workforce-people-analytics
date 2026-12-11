-- Stage 04.02: integrity checks. One row per check in chk_results, plus detail
-- tables for the checks that flag specific rows. Requires 04_01 (rec_* tables).
--
-- status: 'Pass' (meets the threshold), 'Flag' (needs explanation; see
-- docs/validation_log.md), 'Info' (measured and recorded, no threshold).

-- Exact-duplicate rows per sub-agency and month. hash(r) hashes the whole row;
-- the filename column is constant within a month, so it doesn't mask duplicates.
-- A 64-bit hash collision among ~2M rows a month has probability ~1e-7.
CREATE OR REPLACE TABLE chk_dup_by_sub AS
WITH h AS (
    SELECT snapshot_yyyymm AS ym, agency_subelement_code AS sub, hash(r) AS rh
    FROM raw_emp r
),
d AS (
    SELECT ym, sub, count(*) AS n_rows, count(*) - count(DISTINCT rh) AS dup_rows
    FROM h GROUP BY ALL
)
SELECT *,
       median(dup_rows) OVER (PARTITION BY sub ORDER BY ym ROWS BETWEEN 3 PRECEDING AND 3 FOLLOWING) AS local_median_dups,
       dup_rows - local_median_dups AS excess_dups
FROM d;

-- Background duplicates are expected where redaction blanks the fields that
-- distinguish people, and they drift with headcount (IRS: 12-15% of rows). A
-- duplicate submission is a one-month jump, so each month is compared with the
-- median of the seven months centred on it. A spike is >= 500 excess rows and
-- >= 5% of the sub-agency's rows that month.
CREATE OR REPLACE TABLE chk_dup_spikes AS
SELECT * FROM chk_dup_by_sub
WHERE excess_dups >= 500 AND excess_dups >= 0.05 * n_rows
ORDER BY excess_dups DESC;

-- Length of service longer than the person can have been of working age.
-- Upper age of the bracket minus 16, plus one year of slack for rounding.
CREATE OR REPLACE TABLE chk_age_los AS
SELECT month, agency_code, age_bracket, los_years
FROM emp
WHERE age_bracket <> '65 OR MORE'
  AND los_years > CASE age_bracket
        WHEN 'LESS THAN 20' THEN 19 WHEN '20-24' THEN 24 WHEN '25-29' THEN 29
        WHEN '30-34' THEN 34 WHEN '35-39' THEN 39 WHEN '40-44' THEN 44
        WHEN '45-49' THEN 49 WHEN '50-54' THEN 54 WHEN '55-59' THEN 59
        WHEN '60-64' THEN 64 END - 16 + 1;

-- Government-wide month-over-month headcount moves above 1%.
CREATE OR REPLACE TABLE chk_hc_jumps AS
SELECT month, hc_prev, hc, hc - hc_prev AS change, round(100.0 * (hc - hc_prev) / hc_prev, 2) AS change_pct
FROM rec_flow_govt
WHERE hc_prev IS NOT NULL AND abs(hc - hc_prev) > 0.01 * hc_prev
ORDER BY month;

-- Each check returns a value and a rule; status is computed once, below.
--   rule 'eq0': Pass when value = 0     rule 'lt': Pass when value < lim
--   rule 'ge':  Pass when value >= lim  rule 'info': no threshold
--   rule 'flag': always Flag (a known issue explained in validation_log.md)
CREATE OR REPLACE TABLE chk_results AS
WITH
manifest_rows AS (SELECT dataset, sum(rows::BIGINT) AS n FROM manifest GROUP BY 1),
d21 AS (
    SELECT count(*) AS n, count_if(s.occ_cat_reported = l.occ_cat_code) AS agree
    FROM sep s
    JOIN lkp_occ_category l ON s.series = l.series AND s.pay_plan_code = l.pay_plan_code AND s.grade = l.grade
    WHERE s.occ_cat_reported <> 'U'
),
-- D26: harmonized headcount by occupational category around OPM's two re-codings
occ_steps AS (
    SELECT month, occ_cat_code AS cat, count(*) AS hc_harmonized FROM emp
    WHERE month IN (DATE '2024-09-01', DATE '2024-10-01', DATE '2025-03-01', DATE '2025-04-01') GROUP BY ALL
),
occ_step AS (
    SELECT max(abs(100.0 * (b.hc_harmonized - a.hc_harmonized) / a.hc_harmonized)) AS max_pct
    FROM occ_steps a JOIN occ_steps b ON a.cat = b.cat
     AND ((a.month = DATE '2024-09-01' AND b.month = DATE '2024-10-01')
       OR (a.month = DATE '2025-03-01' AND b.month = DATE '2025-04-01'))
    WHERE a.cat IN ('A', 'T', 'C')
),
checks (check_id, check_name, dataset, value, rule, lim, detail) AS (
    SELECT 'I01a', 'Row count matches manifest', 'Employment',
           ((SELECT count(*) FROM emp) - (SELECT n FROM manifest_rows WHERE dataset = 'employment'))::DOUBLE,
           'eq0', NULL::DOUBLE, 'Table rows minus manifest rows'
    UNION ALL SELECT 'I01b', 'Row count matches manifest', 'Separations',
           (SELECT count(*) FROM sep) - (SELECT n FROM manifest_rows WHERE dataset = 'separations'),
           'eq0', NULL, 'Table rows minus manifest rows'
    UNION ALL SELECT 'I01c', 'Row count matches manifest', 'Accessions',
           (SELECT count(*) FROM acc) - (SELECT n FROM manifest_rows WHERE dataset = 'accessions'),
           'eq0', NULL, 'Table rows minus manifest rows'
    UNION ALL SELECT 'I02', 'Exact-duplicate rows, background (% of rows)', 'Employment',
           (SELECT round(100.0 * sum(dup_rows) / sum(n_rows), 2) FROM chk_dup_by_sub),
           'info', NULL, 'Concentrated in redacted sub-agencies, where redaction blanks distinguishing fields'
    UNION ALL SELECT 'I03', 'Duplicate spikes (sub-agency-months)', 'Employment',
           (SELECT count(*) FROM chk_dup_spikes), 'eq0', NULL,
           (SELECT coalesce(string_agg(sub || ' ' || ym || ' (+' || excess_dups::BIGINT || ' rows)', '; ' ORDER BY ym, sub), '') FROM chk_dup_spikes)
    UNION ALL SELECT 'I04', 'Negative length of service', 'All',
           (SELECT count_if(los_years < 0) FROM emp) + (SELECT count_if(los_years < 0) FROM sep)
             + (SELECT count_if(los_years < 0) FROM acc),
           'eq0', NULL, 'Rows with los_years < 0 (mapped to los_band Unknown)'
    UNION ALL SELECT 'I05', 'Length of service over 60 years', 'Employment',
           (SELECT count_if(los_years > 60) FROM emp), 'info', NULL, 'Plausible but rare; kept'
    UNION ALL SELECT 'I06', 'Length of service exceeds working-age span', 'Employment',
           (SELECT count(*) FROM chk_age_los), 'lt', 0.0001 * (SELECT count(*) FROM emp),
           'los_years > upper age of bracket - 16 + 1; limit is 0.01% of rows'
    UNION ALL SELECT 'I07a', 'Salary below D15 floor (nulled)', 'Employment',
           (SELECT count_if(salary_status = 'Below floor') FROM emp), 'info', NULL, 'Under $15,000'
    UNION ALL SELECT 'I07b', 'Salary above D15 ceiling (nulled)', 'Employment',
           (SELECT count_if(salary_status = 'Above ceiling') FROM emp), 'info', NULL, 'Over $600,000'
    UNION ALL SELECT 'I07c', 'Salary nulled by D15 bounds', 'Separations + Accessions',
           (SELECT count_if(salary_status IN ('Below floor', 'Above ceiling')) FROM sep)
             + (SELECT count_if(salary_status IN ('Below floor', 'Above ceiling')) FROM acc),
           'info', NULL, 'Below floor or above ceiling'
    UNION ALL SELECT 'I08', 'Agency missing from a month inside its span', 'Employment',
           (SELECT count(*) FROM rec_flow_agency WHERE hc_missing), 'eq0', NULL,
           (SELECT coalesce(string_agg(agency_code || ' ' || strftime(month, '%Y-%m'), '; ' ORDER BY agency_code, month), '')
              FROM rec_flow_agency WHERE hc_missing)
    UNION ALL SELECT 'I09', 'Government-wide headcount move > 1% in a month', 'Employment',
           (SELECT count(*) FROM chk_hc_jumps), 'info', NULL,
           (SELECT coalesce(string_agg(strftime(month, '%Y-%m') || ' ' || change_pct || '%', '; ' ORDER BY month), '') FROM chk_hc_jumps)
    UNION ALL SELECT 'I10', 'Event effective after its file month', 'Separations + Accessions',
           (SELECT count_if(event_month > file_month) FROM sep) + (SELECT count_if(event_month > file_month) FROM acc),
           'eq0', NULL, 'Future-dated actions'
    UNION ALL SELECT 'I11', 'Event effective before the window', 'Separations + Accessions',
           (SELECT count_if(NOT in_window) FROM sep) + (SELECT count_if(NOT in_window) FROM acc),
           'info', NULL, 'Late-reported actions effective before Oct 2017; excluded from facts'
    UNION ALL SELECT 'I12', 'Unmapped category codes', 'Separations + Accessions',
           (SELECT count_if(sep_group = 'Unmapped') FROM sep) + (SELECT count_if(acc_group = 'Unmapped') FROM acc),
           'eq0', NULL, 'Codes missing from sql/seeds'
    UNION ALL SELECT 'I13', 'Data after Aug 2026 (OPM-flagged Sep/Oct 2026 issues)', 'All',
           (SELECT count_if(month > DATE '2026-08-01') FROM emp) + (SELECT count_if(event_month > DATE '2026-08-01') FROM sep)
             + (SELECT count_if(event_month > DATE '2026-08-01') FROM acc),
           'eq0', NULL, 'Window ends Aug 2026 (D2)'
    UNION ALL SELECT 'I14', 'D21 lookup agrees with reported category (%)', 'Separations',
           (SELECT round(100.0 * agree / n, 2) FROM d21), 'ge', 99, 'Records with a reported category'
    UNION ALL SELECT 'I15', 'Largest Unknown share among band fields (%)', 'Employment',
           (SELECT round(100.0 * greatest(avg((occ_cat_code = 'U')::INT), avg((grade_band = 'Unknown')::INT),
                    avg((los_band = 'Unknown')::INT), avg((age_band = 'Unknown')::INT),
                    avg((tenure_group = 'Unknown')::INT), avg((schedule_group = 'Unknown')::INT)), 3) FROM emp),
           'lt', 0.1, 'Share of employee-months'
    UNION ALL SELECT 'I16', 'Transfers out per transfer in (government-wide)', 'Separations + Accessions',
           (SELECT round(sum(sep_transfer_out) / sum(acc_transfer_in), 2) FROM rec_flow_govt WHERE month >= DATE '2017-10-01'),
           'flag', NULL, 'Should be ~1 if FWD covered every destination agency; see validation_log'
    UNION ALL SELECT 'I17', 'Rows re-coded to the current occupational coding (D26, %)', 'Employment',
           (SELECT round(100.0 * count_if(occ_cat_reported <> 'U' AND occ_cat_code <> occ_cat_reported) / count(*), 2) FROM emp),
           'info', NULL, 'Reported category differs from the current coding; almost all before Oct 2024'
    UNION ALL SELECT 'I18', 'Largest A/T/C headcount step at the OPM re-codings (%)', 'Employment',
           (SELECT round(max_pct, 2) FROM occ_step), 'lt', 2,
           'Sep-Oct 2024 and Mar-Apr 2025 month-on-month change after D26; as reported, Clerical rose 141%'
)
SELECT check_id, check_name, dataset, value,
       CASE rule WHEN 'eq0' THEN '= 0' WHEN 'lt' THEN '< ' || lim WHEN 'ge' THEN '>= ' || lim
                 WHEN 'info' THEN 'none' ELSE 'known issue' END AS threshold,
       CASE rule WHEN 'eq0' THEN CASE WHEN value = 0 THEN 'Pass' ELSE 'Flag' END
                 WHEN 'lt'  THEN CASE WHEN value < lim THEN 'Pass' ELSE 'Flag' END
                 WHEN 'ge'  THEN CASE WHEN value >= lim THEN 'Pass' ELSE 'Flag' END
                 WHEN 'info' THEN 'Info' ELSE 'Flag' END AS status,
       detail
FROM checks
ORDER BY check_id;
