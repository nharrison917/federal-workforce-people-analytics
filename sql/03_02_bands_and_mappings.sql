-- Stage 03.02: bands, mappings, and cleaning rules as SQL macros plus seed tables.
-- No dependency on the raw data, so tests/ can load this file into an empty
-- database and test each rule directly. Decision references are to PLAN.md.

-- Length of service (years, one decimal). Labels are whole-year ranges:
-- "1-2" covers 1.0 to < 3.0, "3-5" covers 3.0 to < 6.0, and so on.
CREATE OR REPLACE MACRO los_band(y) AS CASE
    WHEN y IS NULL OR y < 0 THEN 'Unknown'
    WHEN y < 1  THEN '< 1'
    WHEN y < 3  THEN '1-2'
    WHEN y < 6  THEN '3-5'
    WHEN y < 11 THEN '6-10'
    WHEN y < 21 THEN '11-20'
    ELSE '21+' END;

CREATE OR REPLACE MACRO los_band_order(b) AS CASE b
    WHEN '< 1' THEN 1 WHEN '1-2' THEN 2 WHEN '3-5' THEN 3 WHEN '6-10' THEN 4
    WHEN '11-20' THEN 5 WHEN '21+' THEN 6 ELSE 9 END;

-- Grade band. Grades are only comparable within GS-type plans; other plans
-- (nursing, TSA, FAA, demonstration projects, ...) are kept as their own band.
CREATE OR REPLACE MACRO grade_band(pay_plan_code, grade) AS CASE
    WHEN pay_plan_code IN ('GS', 'GG', 'GL', 'GM') THEN CASE
        WHEN try_cast(grade AS INTEGER) BETWEEN 1 AND 8   THEN 'GS 01-08'
        WHEN try_cast(grade AS INTEGER) BETWEEN 9 AND 12  THEN 'GS 09-12'
        WHEN try_cast(grade AS INTEGER) BETWEEN 13 AND 15 THEN 'GS 13-15'
        ELSE 'Unknown' END
    WHEN pay_plan_code IN ('ES', 'SL', 'ST', 'EX') THEN 'Senior (SES/SL/ST/EX)'
    WHEN pay_plan_code IN ('WG', 'WL', 'WS') THEN 'Federal Wage System'
    WHEN pay_plan_code IS NULL OR trim(pay_plan_code) = '' THEN 'Unknown'
    ELSE 'Other pay plan' END;

-- Age band from OPM's 5-year brackets. 50-59 is split because retirement
-- eligibility (minimum retirement age ~56-57) changes behavior inside it.
CREATE OR REPLACE MACRO age_band(bracket) AS CASE
    WHEN bracket IN ('LESS THAN 20', '20-24', '25-29') THEN 'Under 30'
    WHEN bracket IN ('30-34', '35-39') THEN '30-39'
    WHEN bracket IN ('40-44', '45-49') THEN '40-49'
    WHEN bracket = '50-54' THEN '50-54'
    WHEN bracket = '55-59' THEN '55-59'
    WHEN bracket = '60-64' THEN '60-64'
    WHEN bracket = '65 OR MORE' THEN '65+'
    ELSE 'Unknown' END;

-- Occupational category code, with every sentinel ('NO DATA REPORTED', 'INVALID',
-- '*', NULL) mapped to 'U'. Same rule as the inline CASE in 03_04.
CREATE OR REPLACE MACRO occ_cat_clean(code) AS CASE
    WHEN code IN ('P', 'A', 'T', 'C', 'O', 'B') THEN code ELSE 'U' END;

-- D26: one occupational coding for every row and month. OPM re-coded about 690
-- (series, pay plan, grade) combinations in Oct 2024 and series 1101 again in
-- Mar-Apr 2025, so the reported field mixes two codings across the window.
-- Priority: current coding (lkp_occ_category_current, May 2025 onward), then the
-- reported value (combinations no longer in use), then the D21 all-months lookup
-- (reported value blank), then 'U'.
CREATE OR REPLACE MACRO occ_cat_resolve(current_code, reported, fallback) AS coalesce(
    current_code,
    CASE WHEN occ_cat_clean(reported) <> 'U' THEN reported END,
    fallback,
    'U');

CREATE OR REPLACE MACRO occ_cat_origin(current_code, reported, fallback) AS CASE
    WHEN current_code IS NOT NULL THEN 'Current coding (D26)'
    WHEN occ_cat_clean(reported) <> 'U' THEN 'Reported'
    WHEN fallback IS NOT NULL THEN 'Imputed (D21)'
    ELSE 'Unknown' END;

CREATE OR REPLACE MACRO occ_cat_label(code) AS CASE code
    WHEN 'P' THEN 'Professional' WHEN 'A' THEN 'Administrative'
    WHEN 'T' THEN 'Technical' WHEN 'C' THEN 'Clerical'
    WHEN 'O' THEN 'Other white collar' WHEN 'B' THEN 'Blue collar'
    ELSE 'Unknown' END;

CREATE OR REPLACE MACRO tenure_group(tenure) AS CASE
    WHEN tenure LIKE 'TENURE GROUP 1%' THEN 'Career'
    WHEN tenure LIKE 'TENURE GROUP 2%' THEN 'Career-conditional'
    WHEN tenure LIKE 'TENURE GROUP 3%' THEN 'Term / provisional'
    WHEN tenure LIKE 'NO TENURE GROUP%' THEN 'Temporary / SES / other'
    ELSE 'Unknown' END;

CREATE OR REPLACE MACRO schedule_group(ws) AS CASE
    WHEN ws = 'FULL-TIME' THEN 'Full-time'
    WHEN ws LIKE '%SEASONAL%' THEN 'Seasonal'
    WHEN ws = 'INTERMITTENT' THEN 'Intermittent'
    WHEN ws LIKE 'PART-TIME%' OR ws LIKE 'PHASED%' OR ws = 'BAYLOR PLAN' THEN 'Part-time'
    ELSE 'Unknown' END;

-- Appointment type (D24): tenure group and work schedule collapsed into one
-- 4-value attribute. Schedule wins: seasonal and intermittent staff move in and
-- out of pay status whatever their tenure. Senior executives carry no tenure
-- group but hold permanent appointments.
CREATE OR REPLACE MACRO appointment_type(tenure_grp, schedule_grp, grade_bnd) AS CASE
    WHEN schedule_grp IN ('Seasonal', 'Intermittent') THEN 'Seasonal / intermittent'
    WHEN tenure_grp IN ('Career', 'Career-conditional')
      OR grade_bnd = 'Senior (SES/SL/ST/EX)' THEN 'Permanent'
    WHEN tenure_grp IN ('Term / provisional', 'Temporary / SES / other') THEN 'Term / temporary'
    ELSE 'Unknown' END;

-- Salary cleaning (D15): NULL when redacted, unparseable, or outside $15k-$600k.
CREATE OR REPLACE MACRO salary_clean(raw) AS CASE
    WHEN try_cast(raw AS DOUBLE) BETWEEN 15000 AND 600000 THEN try_cast(raw AS DOUBLE)
    ELSE NULL END;

CREATE OR REPLACE MACRO salary_status(raw) AS CASE
    WHEN raw IS NULL OR trim(raw) = '' THEN 'Missing'
    WHEN upper(raw) LIKE '%REDACT%' THEN 'Redacted'
    WHEN try_cast(raw AS DOUBLE) IS NULL THEN 'Unparseable'
    WHEN try_cast(raw AS DOUBLE) < 15000 THEN 'Below floor'
    WHEN try_cast(raw AS DOUBLE) > 600000 THEN 'Above ceiling'
    ELSE 'OK' END;

-- Period (D19) and provisional flag (D18), keyed on the first day of the month.
CREATE OR REPLACE MACRO period_of(m) AS CASE
    WHEN m < DATE '2025-01-01' THEN 'Baseline'
    WHEN m < DATE '2026-05-01' THEN 'Reshaping'
    ELSE 'After' END;

CREATE OR REPLACE MACRO is_provisional(m) AS m >= DATE '2026-06-01';

-- Federal fiscal year: FY2018 = Oct 2017 - Sep 2018.
CREATE OR REPLACE MACRO fiscal_year(m) AS year(m + INTERVAL 3 MONTH);

-- 'YYYYMM' text to first-of-month DATE
CREATE OR REPLACE MACRO ym_to_date(s) AS try_strptime(s || '01', '%Y%m%d')::DATE;

-- Analysis window (D2)
CREATE OR REPLACE MACRO in_window(m) AS m BETWEEN DATE '2017-10-01' AND DATE '2026-08-01';

CREATE OR REPLACE TABLE map_separation_category AS
SELECT * FROM read_csv('sql/seeds/separation_category_map.csv', header = true);

CREATE OR REPLACE TABLE map_accession_category AS
SELECT * FROM read_csv('sql/seeds/accession_category_map.csv', header = true);
