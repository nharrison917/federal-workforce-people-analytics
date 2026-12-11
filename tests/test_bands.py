# -*- coding: utf-8 -*-
"""Edge-case tests for the Stage 03 band, cleaning, and period rules."""
import pytest


@pytest.mark.parametrize("years, band", [
    (0.0, "< 1"), (0.99, "< 1"), (1.0, "1-2"), (2.99, "1-2"), (3.0, "3-5"),
    (5.99, "3-5"), (6.0, "6-10"), (10.99, "6-10"), (11.0, "11-20"),
    (20.99, "11-20"), (21.0, "21+"), (81.0, "21+"), (-0.1, "Unknown"), ("NULL", "Unknown"),
])
def test_los_band(q, years, band):
    assert q(f"los_band({years})") == band


@pytest.mark.parametrize("plan, grade, band", [
    ("GS", "01", "GS 01-08"), ("GS", "08", "GS 01-08"), ("GS", "09", "GS 09-12"),
    ("GS", "12", "GS 09-12"), ("GS", "13", "GS 13-15"), ("GS", "15", "GS 13-15"),
    ("GL", "07", "GS 01-08"), ("GG", "14", "GS 13-15"),
    ("GS", "*", "Unknown"), ("GS", "REDACTED", "Unknown"), ("GS", "16", "Unknown"),
    ("ES", "00", "Senior (SES/SL/ST/EX)"), ("ST", "00", "Senior (SES/SL/ST/EX)"),
    ("WG", "10", "Federal Wage System"), ("WS", "05", "Federal Wage System"),
    ("VN", "03", "Other pay plan"), ("AD", "00", "Other pay plan"),
    ("", "05", "Unknown"),
])
def test_grade_band(q, plan, grade, band):
    assert q(f"grade_band('{plan}', '{grade}')") == band


def test_grade_band_null_plan(q):
    assert q("grade_band(NULL, '05')") == "Unknown"


@pytest.mark.parametrize("bracket, band", [
    ("LESS THAN 20", "Under 30"), ("25-29", "Under 30"), ("30-34", "30-39"),
    ("45-49", "40-49"), ("50-54", "50-54"), ("55-59", "55-59"), ("60-64", "60-64"),
    ("65 OR MORE", "65+"), ("UNSPECIFIED", "Unknown"),
])
def test_age_band(q, bracket, band):
    assert q(f"age_band('{bracket}')") == band


@pytest.mark.parametrize("raw, clean, status", [
    ("14999.99", None, "Below floor"), ("15000", 15000.0, "OK"), ("86260", 86260.0, "OK"),
    ("600000", 600000.0, "OK"), ("600000.01", None, "Above ceiling"),
    ("327147685", None, "Above ceiling"), ("0", None, "Below floor"),
    ("REDACTED", None, "Redacted"), ("", None, "Missing"), ("abc", None, "Unparseable"),
])
def test_salary_rules(q, raw, clean, status):
    assert q(f"salary_clean('{raw}')") == clean
    assert q(f"salary_status('{raw}')") == status


def test_salary_null(q):
    assert q("salary_clean(NULL)") is None
    assert q("salary_status(NULL)") == "Missing"


@pytest.mark.parametrize("month, period", [
    ("2017-10-01", "Baseline"), ("2024-12-01", "Baseline"), ("2025-01-01", "Reshaping"),
    ("2026-04-01", "Reshaping"), ("2026-05-01", "After"), ("2026-08-01", "After"),
])
def test_period(q, month, period):
    assert q(f"period_of(DATE '{month}')") == period


@pytest.mark.parametrize("month, flag", [("2026-05-01", False), ("2026-06-01", True), ("2026-08-01", True)])
def test_provisional(q, month, flag):
    assert q(f"is_provisional(DATE '{month}')") is flag


@pytest.mark.parametrize("month, flag", [("2017-09-01", False), ("2017-10-01", True),
                                         ("2026-08-01", True), ("2026-09-01", False)])
def test_in_window(q, month, flag):
    assert q(f"in_window(DATE '{month}')") is flag


def test_ym_to_date(q):
    assert str(q("ym_to_date('202509')")) == "2025-09-01"
    assert q("ym_to_date('bad')") is None


@pytest.mark.parametrize("ws, grp", [
    ("FULL-TIME", "Full-time"), ("FULL-TIME SEASONAL", "Seasonal"),
    ("INTERMITTENT SEASONAL", "Seasonal"), ("INTERMITTENT", "Intermittent"),
    ("PART-TIME JOB SHARER", "Part-time"), ("PHASED EMPLOYMENT/PHASED RETIREMENT", "Part-time"),
    ("INVALID", "Unknown"),
])
def test_schedule_group(q, ws, grp):
    assert q(f"schedule_group('{ws}')") == grp


@pytest.mark.parametrize("month, fy", [
    ("2017-09-01", 2017), ("2017-10-01", 2018), ("2018-09-01", 2018),
    ("2024-12-01", 2025), ("2026-08-01", 2026),
])
def test_fiscal_year(q, month, fy):
    assert q(f"fiscal_year(DATE '{month}')") == fy


@pytest.mark.parametrize("code, out", [
    ("P", "P"), ("B", "B"), ("*", "U"), ("NO DATA REPORTED", "U"), ("INVALID", "U"), (None, "U"),
])
def test_occ_cat_clean(q, code, out):
    arg = "NULL" if code is None else f"'{code}'"
    assert q(f"occ_cat_clean({arg})") == out


# D26: current coding first, then the reported value, then the D21 fallback, then 'U'
@pytest.mark.parametrize("current, reported, fallback, code, origin", [
    ("C", "T", "T", "C", "Current coding (D26)"),       # re-coded series: current coding wins over reported
    ("C", None, "T", "C", "Current coding (D26)"),      # blank reported (separations from 2024-06)
    (None, "T", "C", "T", "Reported"),                  # combination no longer in use: keep what OPM reported
    (None, "*", "A", "A", "Imputed (D21)"),             # sentinel reported, fallback available
    (None, "NO DATA REPORTED", None, "U", "Unknown"),
    (None, None, None, "U", "Unknown"),
])
def test_occ_cat_resolve(q, current, reported, fallback, code, origin):
    args = ", ".join("NULL" if v is None else f"'{v}'" for v in (current, reported, fallback))
    assert q(f"occ_cat_resolve({args})") == code
    assert q(f"occ_cat_origin({args})") == origin


def test_current_coding_lookup(con):
    """lkp_occ_category_current: only months from May 2025, majority category per combination."""
    import re
    from conftest import ROOT
    sql = (ROOT / "sql" / "03_03_lookups.sql").read_text(encoding="utf-8")
    stmt = re.search(r"CREATE OR REPLACE TABLE lkp_occ_category_current AS.*?;", sql, re.S).group(0)
    con.execute("""CREATE OR REPLACE TEMP TABLE raw_emp AS SELECT * FROM (VALUES
        ('0303', 'GS', '05', 'T', '202409'), ('0303', 'GS', '05', 'T', '202409'), ('0303', 'GS', '05', 'T', '202409'),
        ('0303', 'GS', '05', 'C', '202505'), ('0303', 'GS', '05', 'C', '202608'),
        ('1101', 'GS', '12', 'A', '202505'), ('1101', 'GS', '12', 'C', '202505'), ('1101', 'GS', '12', 'C', '202506'),
        ('0999', 'GS', '07', '*', '202601')
    ) t(occupational_series_code, pay_plan_code, grade, occupational_category_code, snapshot_yyyymm)""")
    con.execute(stmt)
    got = dict(con.execute("SELECT series, occ_cat_code FROM lkp_occ_category_current").fetchall())
    con.execute("DROP TABLE lkp_occ_category_current; DROP TABLE raw_emp")
    assert got == {"0303": "C", "1101": "C"}   # old Sep 2024 rows ignored; sentinel-only combination absent


@pytest.mark.parametrize("tenure, schedule, grade_band, out", [
    ("Career", "Full-time", "GS 09-12", "Permanent"),
    ("Career-conditional", "Part-time", "GS 01-08", "Permanent"),
    ("Temporary / SES / other", "Full-time", "Senior (SES/SL/ST/EX)", "Permanent"),
    ("Temporary / SES / other", "Full-time", "GS 09-12", "Term / temporary"),
    ("Term / provisional", "Full-time", "Other pay plan", "Term / temporary"),
    ("Career", "Seasonal", "GS 01-08", "Seasonal / intermittent"),
    ("Term / provisional", "Intermittent", "GS 09-12", "Seasonal / intermittent"),
    ("Unknown", "Full-time", "GS 09-12", "Unknown"),
])
def test_appointment_type(q, tenure, schedule, grade_band, out):
    assert q(f"appointment_type('{tenure}', '{schedule}', '{grade_band}')") == out
