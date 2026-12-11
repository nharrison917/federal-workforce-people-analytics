-- Stage 04.03: how much the headline rates move under competing definitions.
-- Requires 04_01 (rec_flow_govt, rec_flow_agency).
--
-- Annual rate = events in the fiscal year / average month-end headcount in that
-- year * 100, annualized by 12 / months observed (FY2026 has 11 months, Oct-Aug).
--
-- Definitions compared:
--   D4  Agency view   all separations, transfers out included (the agency loses
--                     the person).
--       Federal-wide  transfers out excluded (the person stays in federal
--                     service). For symmetry, hires exclude transfers in.
--   D5  Voluntary     quits + voluntary retirements, with and without DRP exits
--                     (DRP exits are coded inside those categories; Stage 03).
--   D18 Basis         effective month vs. file (processing) month.

CREATE OR REPLACE TABLE sens_rates_fy AS
WITH hc AS (
    SELECT fiscal_year(month) AS fy, count(*) AS n_months, avg(hc) AS avg_hc
    FROM rec_flow_govt WHERE month >= DATE '2017-10-01' GROUP BY 1
),
s AS (
    SELECT fiscal_year(event_month) AS fy,
           count(*) AS sep_all,
           count_if(is_transfer_out) AS sep_transfer_out,
           count_if(is_voluntary) AS sep_voluntary,
           count_if(is_voluntary AND is_drp) AS sep_voluntary_drp,
           count_if(is_drp) AS sep_drp
    FROM sep WHERE in_window GROUP BY 1
),
sf AS (
    SELECT fiscal_year(file_month) AS fy, count(*) AS sep_file
    FROM sep WHERE file_month >= DATE '2017-10-01' GROUP BY 1
),
a AS (
    SELECT fiscal_year(event_month) AS fy, count(*) AS acc_all, count_if(NOT is_new_hire) AS acc_transfer_in
    FROM acc WHERE in_window GROUP BY 1
)
SELECT fy, n_months, round(avg_hc) AS avg_hc,
       sep_all, sep_transfer_out, sep_voluntary, sep_voluntary_drp, sep_drp, sep_file, acc_all, acc_transfer_in,
       round(100.0 * sep_all / avg_hc * 12 / n_months, 2)                                   AS sep_rate_agency_view,
       round(100.0 * (sep_all - sep_transfer_out) / avg_hc * 12 / n_months, 2)              AS sep_rate_federal_wide,
       round(sep_rate_agency_view - sep_rate_federal_wide, 2)                               AS d4_diff_pts,
       round(100.0 * sep_voluntary / avg_hc * 12 / n_months, 2)                             AS vol_rate,
       round(100.0 * (sep_voluntary - sep_voluntary_drp) / avg_hc * 12 / n_months, 2)       AS vol_rate_excl_drp,
       round(100.0 * sep_file / avg_hc * 12 / n_months, 2)                                  AS sep_rate_file_basis,
       round(sep_rate_file_basis - sep_rate_agency_view, 2)                                 AS d18_diff_pts,
       round(100.0 * acc_all / avg_hc * 12 / n_months, 2)                                   AS hire_rate_agency_view,
       round(100.0 * (acc_all - acc_transfer_in) / avg_hc * 12 / n_months, 2)               AS hire_rate_federal_wide
FROM hc JOIN s USING (fy) JOIN sf USING (fy) JOIN a USING (fy)
ORDER BY fy;

-- D4 at agency level: does excluding transfers out reorder the agency ranking?
-- Agencies averaging >= 1,000 staff, for the last full Baseline year (FY2024)
-- and the first Reshaping year (FY2025).
CREATE OR REPLACE TABLE sens_rates_agency AS
WITH names AS (SELECT agency_code, arg_max(agency, last_ym) AS agency FROM ref_agency GROUP BY 1),
r AS (
    SELECT agency_code, fiscal_year(month) AS fy, avg(hc) AS avg_hc,
           sum(sep) AS sep_all, sum(sep_transfer_out) AS sep_transfer_out
    FROM rec_flow_agency
    WHERE fiscal_year(month) IN (2024, 2025) AND month >= DATE '2017-10-01'
    GROUP BY ALL HAVING avg(hc) >= 1000
)
SELECT r.fy, r.agency_code, n.agency, round(r.avg_hc) AS avg_hc, r.sep_all, r.sep_transfer_out,
       round(100.0 * r.sep_transfer_out / nullif(r.sep_all, 0), 1)       AS transfer_share_pct,
       round(100.0 * r.sep_all / r.avg_hc, 2)                            AS rate_agency_view,
       round(100.0 * (r.sep_all - r.sep_transfer_out) / r.avg_hc, 2)     AS rate_federal_wide,
       rank() OVER (PARTITION BY r.fy ORDER BY rate_agency_view DESC)    AS rank_agency_view,
       rank() OVER (PARTITION BY r.fy ORDER BY rate_federal_wide DESC)   AS rank_federal_wide,
       rank_federal_wide - rank_agency_view                              AS rank_change
FROM r LEFT JOIN names n USING (agency_code)
ORDER BY r.fy, rank_agency_view;
