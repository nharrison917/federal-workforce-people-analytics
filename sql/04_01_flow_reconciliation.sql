-- Stage 04.01: flow reconciliation.
--
-- Identity tested for every agency and month:
--     headcount(t) = headcount(t-1) + accessions(t) - separations(t)
--     gap(t)       = headcount(t) - [headcount(t-1) + accessions(t) - separations(t)]
-- A positive gap means more people are on the end-of-month snapshot than the
-- recorded flows explain; a negative gap means fewer.
--
-- Three bases for counting events:
--   gap       effective month (D18), the project standard.
--   gap_file  processing (file) month.
--   gap_lag   effective month, except retirements and DRP exits are assumed to
--             leave the snapshot one month later. Many are effective on the last
--             day of a month (Dec 31 retirements, Sep 30 DRP exits); the person is
--             still in pay status on that day, so the end-of-month snapshot still
--             counts them. This is a diagnostic model, not a correction.
--   gap_seasonal  the effective-basis gap computed on seasonal-schedule staff
--             only. Seasonal staff move into non-pay status between seasons
--             without a separation, and back without an accession.
--
-- Depends only on emp, sep and acc, so tests/ can run it on synthetic tables.

CREATE OR REPLACE TABLE rec_calendar AS
SELECT DISTINCT month FROM emp;

-- Every agency code seen in any table, crossed with every snapshot month. An
-- agency that is absent in a month gets headcount 0, so a missing submission
-- shows up as a gap instead of silently disappearing, and agency gaps sum
-- exactly to the government-wide gap.
CREATE OR REPLACE TABLE rec_flow_agency AS
WITH agencies AS (
    SELECT agency_code FROM emp UNION SELECT agency_code FROM sep UNION SELECT agency_code FROM acc
),
grid AS (SELECT a.agency_code, c.month FROM agencies a CROSS JOIN rec_calendar c),
hc AS (
    SELECT agency_code, month, count(*) AS hc,
           count_if(schedule_group = 'Seasonal') AS hc_seasonal
    FROM emp GROUP BY ALL),
a_eff AS (
    SELECT agency_code, event_month AS month, count(*) AS acc,
           count_if(NOT is_new_hire) AS acc_transfer_in,
           count_if(schedule_group = 'Seasonal') AS acc_seasonal
    FROM acc GROUP BY ALL),
s_eff AS (
    SELECT agency_code, event_month AS month, count(*) AS sep,
           count_if(is_transfer_out) AS sep_transfer_out,
           count_if(sep_group LIKE 'Retirement%' OR is_drp) AS sep_month_end,
           count_if(schedule_group = 'Seasonal') AS sep_seasonal
    FROM sep GROUP BY ALL),
a_file AS (SELECT agency_code, file_month AS month, count(*) AS acc_file FROM acc GROUP BY ALL),
s_file AS (SELECT agency_code, file_month AS month, count(*) AS sep_file FROM sep GROUP BY ALL),
j AS (
    SELECT g.agency_code, g.month,
           coalesce(hc.hc, 0)                    AS hc,
           coalesce(hc.hc_seasonal, 0)           AS hc_seasonal,
           coalesce(a_eff.acc_seasonal, 0)       AS acc_seasonal,
           coalesce(s_eff.sep_seasonal, 0)       AS sep_seasonal,
           coalesce(a_eff.acc, 0)                AS acc,
           coalesce(a_eff.acc_transfer_in, 0)    AS acc_transfer_in,
           coalesce(s_eff.sep, 0)                AS sep,
           coalesce(s_eff.sep_transfer_out, 0)   AS sep_transfer_out,
           coalesce(s_eff.sep_month_end, 0)      AS sep_month_end,
           coalesce(a_file.acc_file, 0)          AS acc_file,
           coalesce(s_file.sep_file, 0)          AS sep_file
    FROM grid g
    LEFT JOIN hc     USING (agency_code, month)
    LEFT JOIN a_eff  USING (agency_code, month)
    LEFT JOIN s_eff  USING (agency_code, month)
    LEFT JOIN a_file USING (agency_code, month)
    LEFT JOIN s_file USING (agency_code, month)
)
SELECT *,
       lag(hc) OVER w                                                   AS hc_prev,
       hc - (hc_prev + acc - sep)                                       AS gap,
       hc - (hc_prev + acc_file - sep_file)                             AS gap_file,
       hc - (hc_prev + acc - (sep - sep_month_end) - lag(sep_month_end) OVER w) AS gap_lag,
       hc_seasonal - (lag(hc_seasonal) OVER w + acc_seasonal - sep_seasonal)  AS gap_seasonal,
       -- absent this month but present both before and after: a missing submission
       coalesce(hc = 0
         AND max(hc) OVER (PARTITION BY agency_code ORDER BY month ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) > 0
         AND max(hc) OVER (PARTITION BY agency_code ORDER BY month ROWS BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING) > 0,
         false)                                                         AS hc_missing
FROM j
WINDOW w AS (PARTITION BY agency_code ORDER BY month);

-- Government-wide: the sum over agencies. Transfers between covered agencies
-- appear on both sides (a separation in one agency, an accession in another),
-- so they cancel only if both agencies record them.
CREATE OR REPLACE TABLE rec_flow_govt AS
SELECT month,
       sum(hc) AS hc, sum(hc_prev) AS hc_prev,
       sum(acc) AS acc, sum(acc_transfer_in) AS acc_transfer_in,
       sum(sep) AS sep, sum(sep_transfer_out) AS sep_transfer_out, sum(sep_month_end) AS sep_month_end,
       sum(acc_file) AS acc_file, sum(sep_file) AS sep_file,
       sum(gap) AS gap, sum(gap_file) AS gap_file, sum(gap_lag) AS gap_lag
FROM rec_flow_agency
GROUP BY month;

-- Explained gaps: researched mechanisms (sql/seeds/reconciliation_annotations.csv)
-- joined to agency-months. agency_code '*' matches every agency; calendar_months
-- (pipe-separated, optional) restricts a recurring annotation to those months.
CREATE OR REPLACE TABLE ref_rec_annotations AS
SELECT * FROM read_csv('sql/seeds/reconciliation_annotations.csv', header = true,
    columns = {'annotation_id': 'VARCHAR', 'agency_code': 'VARCHAR', 'month_from': 'DATE',
               'month_to': 'DATE', 'calendar_months': 'VARCHAR', 'mechanism': 'VARCHAR',
               'description': 'VARCHAR'});

-- Agency-months whose effective-basis gap is large: |gap| > 100 and > 1% of the
-- prior headcount. Each gets the first mechanism that fits, in this order:
--   1. 'Missing submission': the agency is absent this month or was absent last
--      month (the return month carries the opposite gap)
--   2. a researched annotation (the first matching id)
--   3. 'Month-end effective dates': the lag model at least halves the gap
--   4. 'Seasonal non-pay status': seasonal staff account for at least half of it
--   5. 'Reverses within one month': the previous or next month's gap cancels at
--      least 75% of it (timing or a temporary reporting dip; the level is right
--      again a month later)
--   6. 'Unexplained'
CREATE OR REPLACE TABLE rec_gap_flags AS
WITH nb AS (
    SELECT *, lag(gap) OVER w AS gap_before, lead(gap) OVER w AS gap_after,
           lag(hc_missing) OVER w AS hc_missing_prev
    FROM rec_flow_agency
    WINDOW w AS (PARTITION BY agency_code ORDER BY month)
),
flagged AS (
    SELECT * FROM nb
    WHERE hc_prev IS NOT NULL
      AND abs(gap) > 100
      AND abs(gap) > 0.01 * hc_prev
)
SELECT f.agency_code, f.month, f.hc_prev, f.hc, f.acc, f.sep, f.gap, f.gap_lag, f.gap_seasonal,
       round(100.0 * f.gap / nullif(f.hc_prev, 0), 2) AS gap_pct,
       a.annotation_id,
       CASE WHEN f.hc_missing OR f.hc_missing_prev THEN 'Missing submission'
            WHEN a.mechanism IS NOT NULL THEN a.mechanism
            WHEN abs(f.gap_lag) <= 0.5 * abs(f.gap) THEN 'Month-end effective dates'
            WHEN abs(f.gap - f.gap_seasonal) <= 0.5 * abs(f.gap) THEN 'Seasonal non-pay status'
            WHEN abs(f.gap + f.gap_after) <= 0.25 * abs(f.gap)
              OR abs(f.gap + f.gap_before) <= 0.25 * abs(f.gap) THEN 'Reverses within one month'
            ELSE 'Unexplained' END AS mechanism
FROM flagged f
LEFT JOIN ref_rec_annotations a
       ON (a.agency_code = '*' OR a.agency_code = f.agency_code)
      AND f.month BETWEEN a.month_from AND a.month_to
      AND (a.calendar_months IS NULL
           OR list_contains(string_split(a.calendar_months, '|'), month(f.month)::VARCHAR))
QUALIFY row_number() OVER (PARTITION BY f.agency_code, f.month ORDER BY a.annotation_id NULLS LAST) = 1;
