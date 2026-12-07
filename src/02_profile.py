# -*- coding: utf-8 -*-
"""Stage 02: profile the downloaded FWD Parquet files.

Writes CSVs to reports/profile/ and prints a summary. Sections:
  A. schema stability across every file
  B. null / blank / REDACTED share per column, by year
  C. category frequencies for key categorical fields, by year
  D. numeric fields: cast failures, ranges, salary quantiles (for D12 bounds)
  E. salary and field redaction by agency (for the D1 agency list)
  F. separations/accessions: effective month vs. file month; DRP flag by month
  G. employment: snapshot_yyyymm vs. file month

Usage:  python src/02_profile.py [--sections ABCDEFG]
"""
import argparse
import time
from pathlib import Path

import duckdb
import pandas as pd
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "reports" / "profile"
DATASETS = ["employment", "accessions", "separations"]


def log(msg: str) -> None:
    print(msg, flush=True)


def src(ds: str) -> str:
    """read_parquet over current files only (manifest), with file month column."""
    man = pd.read_csv(RAW / "manifest.csv")
    files = [str(RAW / ds / f).replace("\\", "/") for f in man.loc[man.dataset == ds, "filename"]]
    lst = ", ".join(f"'{f}'" for f in files)
    return (f"(SELECT *, regexp_extract(filename, '_(\\d{{6}})_', 1) AS file_ym, "
            f"left(regexp_extract(filename, '_(\\d{{6}})_', 1), 4) AS file_year "
            f"FROM read_parquet([{lst}], filename=true, union_by_name=true))")


def save(df: pd.DataFrame, name: str) -> pd.DataFrame:
    df.to_csv(OUT / f"{name}.csv", index=False)
    log(f"    wrote reports/profile/{name}.csv ({len(df)} rows)")
    return df


def timed(label):
    def deco(fn):
        def wrap(*a, **k):
            log(f"\n=== {label}")
            t = time.time()
            r = fn(*a, **k)
            log(f"    ({time.time() - t:.0f}s)")
            return r
        return wrap
    return deco


@timed("A. schema stability")
def section_a(con):
    man = pd.read_csv(RAW / "manifest.csv")
    rows = []
    for ds in DATASETS:
        sub = man[man.dataset == ds].sort_values("ym")
        ref = pq.read_schema(RAW / ds / sub.iloc[-1]["filename"])
        ref_cols = set(ref.names)
        for _, r in sub.iterrows():
            s = pq.read_schema(RAW / ds / r["filename"])
            non_str = [f"{f.name}:{f.type}" for f in s if str(f.type) not in ("string", "large_string")]
            rows.append({"dataset": ds, "ym": r["ym"], "ncols": len(s.names),
                         "missing_vs_latest": ";".join(sorted(ref_cols - set(s.names))),
                         "extra_vs_latest": ";".join(sorted(set(s.names) - ref_cols)),
                         "non_string_cols": ";".join(non_str)})
    df = save(pd.DataFrame(rows), "a_schema_by_file")
    for ds, g in df.groupby("dataset"):
        drift = g[(g.missing_vs_latest != "") | (g.extra_vs_latest != "")]
        log(f"    {ds}: ncols {g.ncols.min()}-{g.ncols.max()}; files differing from latest: {len(drift)}; "
            f"files with non-string cols: {(g.non_string_cols != '').sum()}")
        for col in ("missing_vs_latest", "extra_vs_latest"):
            vals = drift[col][drift[col] != ""]
            if len(vals):
                log(f"      {col}: {vals.value_counts().to_dict()}")


@timed("B. null / blank / REDACTED share per column, by year")
def section_b(con):
    out = []
    for ds in DATASETS:
        cols = [c for c in con.sql(f"DESCRIBE SELECT * FROM {src(ds)}").df()["column_name"]
                if c not in ("filename", "file_ym", "file_year")]
        aggs = ", ".join(
            f"count_if(\"{c}\" IS NULL) AS \"{c}__null\", "
            f"count_if(trim(\"{c}\") = '') AS \"{c}__blank\", "
            f"count_if(upper(\"{c}\") LIKE '%REDACT%') AS \"{c}__redacted\""
            for c in cols)
        log(f"    {ds}: scanning {len(cols)} columns")
        wide = con.sql(f"SELECT file_year, count(*) AS n, {aggs} FROM {src(ds)} GROUP BY 1 ORDER BY 1").df()
        long = wide.melt(id_vars=["file_year", "n"], var_name="col_metric", value_name="count")
        long[["column", "metric"]] = long["col_metric"].str.rsplit("__", n=1, expand=True)
        long = long.pivot_table(index=["file_year", "n", "column"], columns="metric",
                                values="count").reset_index()
        long.insert(0, "dataset", ds)
        out.append(long)
        tot = long.groupby("column")[["n", "null", "blank", "redacted"]].sum()
        tot = tot.assign(pct_any=lambda d: 100 * (d["null"] + d["blank"] + d["redacted"]) / d["n"])
        flagged = tot[tot.pct_any > 0.5].sort_values("pct_any", ascending=False)
        log(f"    {ds}: columns with >0.5% null/blank/redacted (all years):")
        for c, r in flagged.iterrows():
            log(f"      {c:45s} null {100*r['null']/r['n']:5.1f}%  blank {100*r['blank']/r['n']:5.1f}%  "
                f"redacted {100*r['redacted']/r['n']:5.1f}%")
    save(pd.concat(out, ignore_index=True), "b_column_quality_by_year")


CATEGORICALS = {
    "employment": ["age_bracket", "occupational_category", "pay_plan", "grade", "tenure",
                   "work_schedule", "supervisory_status", "appointment_type",
                   "education_level_bracket", "stem_occupation", "veteran_indicator",
                   "cfo_act_agency_indicator", "pay_basis", "position_occupied"],
    "separations": ["separation_category", "drp_indicator", "pathways_group", "age_bracket",
                    "occupational_category", "work_schedule", "tenure"],
    "accessions": ["accession_category", "pathways_group", "age_bracket",
                   "occupational_category", "work_schedule", "tenure"],
}


@timed("C. category frequencies by year")
def section_c(con):
    out = []
    for ds, cols in CATEGORICALS.items():
        log(f"    {ds}: {len(cols)} fields")
        sel = ", ".join(f'"{c}"' for c in cols)
        df = con.sql(f"""
            SELECT file_year, field, coalesce(value, '<NULL>') AS value, count(*) AS n
            FROM (UNPIVOT (SELECT file_year, {sel} FROM {src(ds)})
                  ON {sel} INTO NAME field VALUE value)
            GROUP BY ALL ORDER BY field, file_year, n DESC""").df()
        df.insert(0, "dataset", ds)
        out.append(df)
    df = save(pd.concat(out, ignore_index=True), "c_category_freq_by_year")
    # Values that appear in some years but not others (category drift)
    for (ds, field), g in df.groupby(["dataset", "field"]):
        years = g.file_year.nunique()
        part = g.groupby("value").file_year.nunique()
        part = part[part < years]
        if 0 < len(part) <= 12:
            log(f"    {ds}.{field}: values not present every year: {part.to_dict()}")
        elif len(part) > 12:
            log(f"    {ds}.{field}: {len(part)} values not present every year")


@timed("D. numeric fields")
def section_d(con):
    e = src("employment")
    num = con.sql(f"""
        SELECT
          count_if(annualized_adjusted_basic_pay NOT ILIKE '%REDACT%'
                   AND try_cast(annualized_adjusted_basic_pay AS DOUBLE) IS NULL) AS pay_cast_fail,
          min(try_cast(annualized_adjusted_basic_pay AS DOUBLE)) AS pay_min,
          max(try_cast(annualized_adjusted_basic_pay AS DOUBLE)) AS pay_max,
          count_if(try_cast(annualized_adjusted_basic_pay AS DOUBLE) <= 0) AS pay_nonpositive,
          count_if(length_of_service_years NOT ILIKE '%REDACT%'
                   AND try_cast(length_of_service_years AS DOUBLE) IS NULL) AS los_cast_fail,
          min(try_cast(length_of_service_years AS DOUBLE)) AS los_min,
          max(try_cast(length_of_service_years AS DOUBLE)) AS los_max,
          count_if(try_cast(length_of_service_years AS DOUBLE) < 0) AS los_negative,
          count_if(try_cast(length_of_service_years AS DOUBLE) > 60) AS los_over_60,
          count_if(service_computation_date_leave NOT ILIKE '%REDACT%'
                   AND try_cast(service_computation_date_leave AS DATE) IS NULL) AS scd_cast_fail
        FROM {e}""").df()
    save(num, "d_numeric_summary")
    log("    " + num.T.to_string(header=False).replace("\n", "\n    "))

    q = con.sql(f"""
        WITH p AS (SELECT file_year, pay_plan_code, pay_plan, pay_basis,
                          try_cast(annualized_adjusted_basic_pay AS DOUBLE) AS pay
                   FROM {e} WHERE try_cast(annualized_adjusted_basic_pay AS DOUBLE) IS NOT NULL)
        SELECT pay_plan_code, any_value(pay_plan) AS pay_plan, any_value(pay_basis) AS pay_basis,
               count(*) AS n, min(pay) AS min,
               quantile_cont(pay, [0.001, 0.01, 0.5, 0.99, 0.999]) AS q, max(pay) AS max
        FROM p GROUP BY 1 ORDER BY n DESC""").df()
    qs = pd.DataFrame(q.pop("q").tolist(), columns=["p0_1", "p1", "p50", "p99", "p99_9"])
    q = save(pd.concat([q, qs], axis=1), "d_salary_by_pay_plan")
    log("    salary by pay plan (top 12 by rows):")
    log("    " + q.head(12)[["pay_plan_code", "pay_basis", "n", "min", "p0_1", "p50", "p99_9", "max"]]
        .to_string(index=False).replace("\n", "\n    "))

    gs = con.sql(f"""
        SELECT file_year, count(*) AS n,
               min(pay) AS min, quantile_cont(pay, 0.001) AS p0_1, median(pay) AS p50,
               quantile_cont(pay, 0.999) AS p99_9, max(pay) AS max,
               count_if(pay < 15000) AS under_15k, count_if(pay > 250000) AS over_250k
        FROM (SELECT file_year, try_cast(annualized_adjusted_basic_pay AS DOUBLE) AS pay
              FROM {e} WHERE pay_plan_code = 'GS') WHERE pay IS NOT NULL
        GROUP BY 1 ORDER BY 1""").df()
    save(gs, "d_salary_gs_by_year")
    log("    GS salary by year:")
    log("    " + gs.to_string(index=False).replace("\n", "\n    "))


@timed("E. redaction by agency")
def section_e(con):
    df = con.sql(f"""
        SELECT agency_code, any_value(agency) AS agency, file_year, count(*) AS n,
               count_if(annualized_adjusted_basic_pay ILIKE '%REDACT%') AS pay_red,
               count_if(grade ILIKE '%REDACT%') AS grade_red,
               count_if(occupational_series ILIKE '%REDACT%') AS series_red,
               count_if(occupational_category ILIKE '%REDACT%') AS occcat_red,
               count_if(duty_station_state ILIKE '%REDACT%') AS state_red,
               count_if(length_of_service_years ILIKE '%REDACT%') AS los_red,
               count_if(age_bracket ILIKE '%REDACT%') AS age_red
        FROM {src('employment')} GROUP BY 1, 3 ORDER BY 1, 3""").df()
    save(df, "e_redaction_by_agency_year")
    tot = df.groupby(["agency_code", "agency"])[[c for c in df.columns if c.endswith("_red") or c == "n"]].sum()
    pct = (100 * tot.drop(columns="n").div(tot["n"], axis=0)).round(1)
    pct.insert(0, "avg_monthly_hc", (tot["n"] / df.groupby(["agency_code", "agency"]).size().mul(12)
                                     .div(df.groupby(["agency_code", "agency"]).size())).round(0))
    big = pct.join(tot["n"]).sort_values("n", ascending=False)
    log("    largest 25 agencies, % redacted (all years):")
    log("    " + big.head(25).drop(columns=["n", "avg_monthly_hc"]).to_string().replace("\n", "\n    "))
    share = tot["n"].sum()
    for thr in (1, 5, 10):
        keep = pct[pct.pay_red < thr]
        log(f"    agencies with salary redaction < {thr}%: {len(keep)} of {len(pct)}, "
            f"covering {100 * tot.loc[keep.index, 'n'].sum() / share:.1f}% of employee-months")


@timed("F. separations/accessions timing and DRP flag")
def section_f(con):
    out = []
    for ds in ("separations", "accessions"):
        df = con.sql(f"""
            SELECT file_ym, personnel_action_effective_date_yyyymm AS eff_ym, count(*) AS n
            FROM {src(ds)} GROUP BY 1, 2 ORDER BY 1, 2""").df()
        df.insert(0, "dataset", ds)
        out.append(df)
        same = df[df.file_ym == df.eff_ym].n.sum()
        log(f"    {ds}: {100 * same / df.n.sum():.2f}% of records have effective month = file month; "
            f"distinct eff months per file: max {df.groupby('file_ym').size().max()}")
        off = df[df.file_ym != df.eff_ym]
        if len(off):
            log(f"      examples: {off.sort_values('n', ascending=False).head(5).to_dict('records')}")
    save(pd.concat(out, ignore_index=True), "f_effective_vs_file_month")

    drp = con.sql(f"""
        SELECT file_ym, coalesce(drp_indicator, '<NULL>') AS drp_indicator, count(*) AS n
        FROM {src('separations')} GROUP BY 1, 2 ORDER BY 1, 2""").df()
    save(drp, "f_drp_by_month")
    wide = drp.pivot_table(index="file_ym", columns="drp_indicator", values="n", fill_value=0)
    log("    DRP indicator by month (2024-10 onward):")
    log("    " + wide[wide.index >= "202410"].to_string().replace("\n", "\n    "))


@timed("G. employment snapshot month vs. file month")
def section_g(con):
    df = con.sql(f"""SELECT file_ym, snapshot_yyyymm, count(*) AS n
                     FROM {src('employment')} GROUP BY 1, 2 ORDER BY 1""").df()
    save(df, "g_snapshot_vs_file_month")
    bad = df[df.file_ym != df.snapshot_yyyymm]
    log(f"    files: {df.file_ym.nunique()}; rows where snapshot_yyyymm != file month: {bad.n.sum()}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sections", default="ABCDEFG")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    t0 = time.time()
    for s in args.sections.upper():
        {"A": section_a, "B": section_b, "C": section_c, "D": section_d,
         "E": section_e, "F": section_f, "G": section_g}[s](con)
    log(f"\n=== profile complete in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
