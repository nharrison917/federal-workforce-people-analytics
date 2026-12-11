-- Stage 03.04: slim, typed, analysis-ready tables (one row per person-month or
-- per personnel action). Materialized rather than left as views because the raw
-- Parquet is all-string and ~7.6 GB; Stages 04-06 query these repeatedly.
--
-- Occupational category (D26): occ_cat_code is harmonized to the current OPM
-- coding in every month and table; occ_cat_reported keeps OPM's value as filed;
-- occ_cat_source says which rule supplied occ_cat_code (see occ_cat_resolve).

-- Employment: one row per employee per monthly snapshot.
CREATE OR REPLACE TABLE emp AS
SELECT
    ym_to_date(e.snapshot_yyyymm)                         AS month,
    e.agency_code,
    e.agency_subelement_code,
    occ_cat_resolve(c.occ_cat_code, e.occupational_category_code, l.occ_cat_code) AS occ_cat_code,
    occ_cat_origin(c.occ_cat_code, e.occupational_category_code, l.occ_cat_code)  AS occ_cat_source,
    occ_cat_clean(e.occupational_category_code)        AS occ_cat_reported,
    e.occupational_series_code                            AS series,
    e.pay_plan_code,
    e.grade,
    grade_band(e.pay_plan_code, e.grade)                  AS grade_band,
    try_cast(e.length_of_service_years AS DOUBLE)         AS los_years,
    los_band(los_years)                                   AS los_band,
    e.age_bracket,
    age_band(e.age_bracket)                               AS age_band,
    tenure_group(e.tenure)                                AS tenure_group,
    schedule_group(e.work_schedule)                       AS schedule_group,
    salary_clean(e.annualized_adjusted_basic_pay)         AS salary,
    salary_status(e.annualized_adjusted_basic_pay)        AS salary_status,
    coalesce(p.in_pay_population, false)                  AS in_pay_population,
    period_of(month)                                      AS period
FROM raw_emp e
LEFT JOIN lkp_occ_category_current c
       ON e.occupational_series_code = c.series AND e.pay_plan_code = c.pay_plan_code AND e.grade = c.grade
LEFT JOIN lkp_occ_category l
       ON e.occupational_series_code = l.series AND e.pay_plan_code = l.pay_plan_code AND e.grade = l.grade
LEFT JOIN lkp_pay_agencies p USING (agency_code);

-- Separations: one row per separation action. event_month = effective month (D18).
CREATE OR REPLACE TABLE sep AS
SELECT
    ym_to_date(s.personnel_action_effective_date_yyyymm)  AS event_month,
    ym_to_date(regexp_extract(s.filename, '_(\d{6})_', 1)) AS file_month,
    s.agency_code,
    s.agency_subelement_code,
    occ_cat_resolve(c.occ_cat_code, s.occupational_category_code, l.occ_cat_code) AS occ_cat_code,
    occ_cat_origin(c.occ_cat_code, s.occupational_category_code, l.occ_cat_code)  AS occ_cat_source,
    occ_cat_clean(s.occupational_category_code)        AS occ_cat_reported,
    s.occupational_series_code                            AS series,
    s.pay_plan_code,
    s.grade,
    grade_band(s.pay_plan_code, s.grade)                  AS grade_band,
    try_cast(s.length_of_service_years AS DOUBLE)         AS los_years,
    los_band(los_years)                                   AS los_band,
    s.age_bracket,
    age_band(s.age_bracket)                               AS age_band,
    tenure_group(s.tenure)                                AS tenure_group,
    schedule_group(s.work_schedule)                       AS schedule_group,
    salary_clean(s.annualized_adjusted_basic_pay)         AS salary,
    salary_status(s.annualized_adjusted_basic_pay)        AS salary_status,
    coalesce(p.in_pay_population, false)                  AS in_pay_population,
    s.separation_category_code                            AS sep_code,
    coalesce(m.sep_group, 'Unmapped')                     AS sep_group,
    coalesce(m.is_voluntary, false)                       AS is_voluntary,
    coalesce(m.is_transfer_out, false)                    AS is_transfer_out,
    s.drp_indicator = 'Y'                                 AS is_drp,
    period_of(event_month)                                AS period,
    is_provisional(event_month)                           AS is_provisional,
    in_window(event_month)                                AS in_window
FROM raw_sep s
LEFT JOIN map_separation_category m USING (separation_category_code)
LEFT JOIN lkp_occ_category_current c
       ON s.occupational_series_code = c.series AND s.pay_plan_code = c.pay_plan_code AND s.grade = c.grade
LEFT JOIN lkp_occ_category l
       ON s.occupational_series_code = l.series AND s.pay_plan_code = l.pay_plan_code AND s.grade = l.grade
LEFT JOIN lkp_pay_agencies p USING (agency_code);

-- Accessions: one row per accession action. event_month = effective month (D18).
CREATE OR REPLACE TABLE acc AS
SELECT
    ym_to_date(a.personnel_action_effective_date_yyyymm)  AS event_month,
    ym_to_date(regexp_extract(a.filename, '_(\d{6})_', 1)) AS file_month,
    a.agency_code,
    a.agency_subelement_code,
    occ_cat_resolve(c.occ_cat_code, a.occupational_category_code, l.occ_cat_code) AS occ_cat_code,
    occ_cat_origin(c.occ_cat_code, a.occupational_category_code, l.occ_cat_code)  AS occ_cat_source,
    occ_cat_clean(a.occupational_category_code)        AS occ_cat_reported,
    a.occupational_series_code                            AS series,
    a.pay_plan_code,
    a.grade,
    grade_band(a.pay_plan_code, a.grade)                  AS grade_band,
    try_cast(a.length_of_service_years AS DOUBLE)         AS los_years,
    los_band(los_years)                                   AS los_band,
    a.age_bracket,
    age_band(a.age_bracket)                               AS age_band,
    tenure_group(a.tenure)                                AS tenure_group,
    schedule_group(a.work_schedule)                       AS schedule_group,
    salary_clean(a.annualized_adjusted_basic_pay)         AS salary,
    salary_status(a.annualized_adjusted_basic_pay)        AS salary_status,
    coalesce(p.in_pay_population, false)                  AS in_pay_population,
    a.accession_category_code                             AS acc_code,
    coalesce(m.acc_group, 'Unmapped')                     AS acc_group,
    coalesce(m.is_new_hire, false)                        AS is_new_hire,
    a.pathways_group IS NOT NULL                          AS is_pathways,
    period_of(event_month)                                AS period,
    is_provisional(event_month)                           AS is_provisional,
    in_window(event_month)                                AS in_window
FROM raw_acc a
LEFT JOIN map_accession_category m USING (accession_category_code)
LEFT JOIN lkp_occ_category_current c
       ON a.occupational_series_code = c.series AND a.pay_plan_code = c.pay_plan_code AND a.grade = c.grade
LEFT JOIN lkp_occ_category l
       ON a.occupational_series_code = l.series AND a.pay_plan_code = l.pay_plan_code AND a.grade = l.grade
LEFT JOIN lkp_pay_agencies p USING (agency_code);
