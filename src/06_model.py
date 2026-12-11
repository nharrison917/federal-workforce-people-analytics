# -*- coding: utf-8 -*-
"""Stage 06: who leaves, when, and how pay relates to it.

1. Rate model. Negative binomial (NB2) regression of separations per cell
   (fiscal year x agency x length-of-service band x grade band x occupational
   category x age band x appointment type) with log person-years as the
   exposure. Fiscal-year fixed effects (D20), government-wide (D17), agency
   controls. Fitted for voluntary and all federal-wide separations, on the
   Baseline (the main model) and on Reshaping (for comparison). Poisson first;
   overdispersion is measured and the NB alpha is estimated by maximum
   likelihood. 95% CIs use standard errors clustered by agency.
2. Out-of-sample check (D14): the Baseline model predicts Reshaping-period
   separations; observed / expected shows where reshaping exits exceeded
   normal turnover.
3. Tenure curve: separation rate by single year of service (Baseline). Needs
   the Stage 03 warehouse for exact length of service; skipped if it is absent
   (the committed output stays valid).
4. Pay and retention: leaver vs. workforce salary, raw and within segments.
   Descriptive only.

Inputs: data/processed/*.parquet (Stage 05), so a fresh clone can rerun 1, 2, 4.
Outputs: data/processed/model_*.csv, reports/model/ (charts, summary),
models/*.json (metadata) and models/*.pkl (fitted results, gitignored).
Language rule: results describe associations, not causes.

Usage:  python src/06_model.py
"""
import json
import os
import pickle
import time
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import statsmodels.api as sm
from patsy import build_design_matrices, dmatrices

ROOT = Path(__file__).resolve().parents[1]
P = ROOT / "data" / "processed"
DB = ROOT / "data" / "interim" / "fwd.duckdb"
OUT = ROOT / "reports" / "model"
MODELS = ROOT / "models"

BASELINE = ("2017-10-01", "2024-12-01")
RESHAPING = ("2025-01-01", "2026-04-01")
MIN_AGENCY_HC = 1000          # smaller agencies are pooled as "Other"
EXPECTED_FY = 2024            # year effect used to project Baseline rates into Reshaping

# Reference levels: a mid-career, mid-grade, permanent administrative employee
# in the largest agency in a normal pre-COVID year.
REF = {"los_band": "6-10", "grade_band": "GS 09-12", "occ_cat_code": "A", "age_band": "40-49",
       "appointment_type": "Permanent", "agency": "VA", "fy": 2019}
FACTORS = [("los_band", "Length of service (years)"), ("grade_band", "Grade band"),
           ("occ_cat_code", "Occupational category"), ("age_band", "Age band"),
           ("appointment_type", "Appointment type"), ("agency", "Agency"), ("fy", "Fiscal year")]
OUTCOMES = {"voluntary": ("sep_vol", "Voluntary separations (quits + voluntary retirements)"),
            "all": ("sep_fw", "All separations, federal-wide (excl. transfers out)")}
OCC = {"P": "Professional", "A": "Administrative", "T": "Technical", "C": "Clerical",
       "O": "Other white collar", "B": "Blue collar"}
# natural display order of band levels (labels are unique across factors, so one rank map serves all)
LEVEL_ORDER = [["< 1", "1-2", "3-5", "6-10", "11-20", "21+"],
               ["GS 01-08", "GS 09-12", "GS 13-15", "Senior (SES/SL/ST/EX)", "Federal Wage System", "Other pay plan"],
               list(OCC.values()),
               ["Under 30", "30-39", "40-49", "50-54", "55-59", "60-64", "65+"],
               ["Permanent", "Term / temporary", "Seasonal / intermittent"]]
LEVEL_RANK = {lvl: i for levels in LEVEL_ORDER for i, lvl in enumerate(levels)}


BLUE, ORANGE, NEUTRAL = "#257de0", "#f47230", "#9c9c9c"
TEXT, TEXT_2, GRID = "#191919", "#666666", "#e6e6e6"


def rhs(with_fy: bool) -> str:
    terms = [f"C({k}, Treatment({REF[k]!r}))" for k, _ in FACTORS if k != "fy" or with_fy]
    return " + ".join(terms)


def sort_levels(df, group_col, level_col):
    """Keep groups in first-appearance order; bands in natural order; anything else alphabetical."""
    groups = {g: i for i, g in enumerate(df[group_col].drop_duplicates())}
    key = pd.DataFrame({"g": df[group_col].map(groups), "r": df[level_col].map(LEVEL_RANK).fillna(999),
                        "s": df[level_col].astype(str)}, index=df.index)
    return df.loc[key.sort_values(["g", "r", "s"], kind="stable").index].reset_index(drop=True)


# ------------------------------------------------------------------ data

def connect_facts():
    con = duckdb.connect()
    con.execute("CREATE MACRO fiscal_year(m) AS year(m + INTERVAL 3 MONTH)")
    for t in ("fact_headcount", "fact_separations", "dim_agency", "dim_separation_category"):
        con.execute(f"CREATE VIEW {t} AS SELECT * FROM read_parquet('{(P / (t + '.parquet')).as_posix()}')")
    return con


KEYS = "fy, agency_code, los_band, grade_band, occ_cat_code, age_band, appointment_type"
UNKNOWN = ("los_band = 'Unknown' OR grade_band = 'Unknown' OR occ_cat_code = 'U' "
           "OR age_band = 'Unknown' OR appointment_type = 'Unknown'")


def load_cells(con, start, end, by_fy=True):
    """Cells with person-years and separation counts; reports what is dropped.

    by_fy=False pools the whole period into one cell per segment (fy = 0). The
    Reshaping model has no year term, and splitting its 16 months across two
    fiscal years would leave segments with exits but no exposure in one of them.
    """
    fy = "fiscal_year(month)" if by_fy else "0"
    con.execute(f"""CREATE OR REPLACE TEMP TABLE c AS
    WITH h AS (
        SELECT {fy} AS fy, a.agency_code, los_band, grade_band, occ_cat_code, age_band, appointment_type,
               sum(headcount) / 12.0 AS py
        FROM fact_headcount JOIN dim_agency a USING (agency_subelement_code)
        WHERE month BETWEEN DATE '{start}' AND DATE '{end}' GROUP BY ALL),
    s AS (
        SELECT {fy} AS fy, a.agency_code, los_band, grade_band, occ_cat_code, age_band, appointment_type,
               sum(separations) FILTER (WHERE k.is_voluntary)                    AS sep_vol,
               sum(separations) FILTER (WHERE k.is_voluntary AND NOT f.is_drp)   AS sep_vol_xdrp,
               sum(separations) FILTER (WHERE k.counts_federal_wide)             AS sep_fw,
               sum(separations) FILTER (WHERE k.counts_federal_wide AND NOT f.is_drp) AS sep_fw_xdrp
        FROM fact_separations f JOIN dim_agency a USING (agency_subelement_code)
        JOIN dim_separation_category k USING (sep_group)
        WHERE month BETWEEN DATE '{start}' AND DATE '{end}' GROUP BY ALL)
    SELECT * FROM h FULL JOIN s USING ({KEYS})""")
    # Unknown band first: from 2024 some separations carry blank pay plan and grade
    # (Unknown grade band), and Employment has almost no such rows to match.
    lost = con.sql(f"""SELECT coalesce(sum(sep_fw) FILTER (WHERE {UNKNOWN}), 0) AS unknown_band,
                              coalesce(sum(sep_fw) FILTER (WHERE py IS NULL AND NOT ({UNKNOWN})), 0) AS no_exposure,
                              sum(sep_fw) AS total FROM c""").df().iloc[0]
    df = con.sql(f"""SELECT {KEYS}, py, coalesce(sep_vol, 0) AS sep_vol, coalesce(sep_vol_xdrp, 0) AS sep_vol_xdrp,
                            coalesce(sep_fw, 0) AS sep_fw, coalesce(sep_fw_xdrp, 0) AS sep_fw_xdrp
                     FROM c WHERE py IS NOT NULL AND NOT ({UNKNOWN})""").df()
    return df, lost


# ------------------------------------------------------------------ models

def fit_model(df, y, with_fy, label):
    """Poisson, overdispersion diagnostics, then NB2 by maximum likelihood."""
    t0 = time.time()
    formula = f"{y} ~ {rhs(with_fy)}"
    yv, X = dmatrices(formula, df, return_type="dataframe")
    groups = pd.factorize(df.agency_code)[0]
    pois = sm.GLM(yv, X, family=sm.families.Poisson(), exposure=df.py.values).fit()
    disp = pois.pearson_chi2 / pois.df_resid
    mu, yy = pois.mu, yv.values.ravel()
    aux = sm.OLS(((yy - mu) ** 2 - yy) / mu, mu).fit()          # Cameron-Trivedi test
    nb = sm.NegativeBinomial(yv, X, loglike_method="nb2", exposure=df.py.values).fit(
        start_params=np.append(pois.params.values, max(aux.params[0], 0.1)),
        method="bfgs", maxiter=3000, disp=0, cov_type="cluster", cov_kwds={"groups": groups})
    alpha = float(nb.params["alpha"])
    nb_glm = sm.GLM(yv, X, family=sm.families.NegativeBinomial(alpha=alpha), exposure=df.py.values).fit()
    meta = {
        "model": label, "formula": formula, "family": "NegativeBinomial (NB2), alpha by maximum likelihood",
        "exposure": "person-years (sum of month-end headcount / 12)", "cov_type": "cluster-robust by agency_code",
        "n_clusters": int(len(set(groups))), "n_cells": int(len(df)), "events": int(yy.sum()),
        "person_years": round(float(df.py.sum()), 1), "converged": bool(nb.mle_retvals["converged"]),
        "alpha": round(alpha, 4), "poisson_pearson_dispersion": round(float(disp), 2),
        "cameron_trivedi_alpha": round(float(aux.params[0]), 4), "cameron_trivedi_t": round(float(aux.tvalues[0]), 1),
        "nb_pearson_dispersion": round(float(nb_glm.pearson_chi2 / nb_glm.df_resid), 2),
        "aic_poisson": round(float(pois.aic)), "aic_nb": round(float(nb.aic)),
        "reference_levels": {k: str(v) for k, v in REF.items() if k != "fy" or with_fy},
        "seconds": round(time.time() - t0),
    }
    print(f"    {label}: {meta['n_cells']:,} cells, {meta['events']:,} events, alpha={alpha:.3f}, "
          f"Poisson dispersion={disp:.2f}, AIC {meta['aic_poisson']:,} -> {meta['aic_nb']:,} ({meta['seconds']}s)", flush=True)
    return nb, X.design_info, meta


def irr_table(res, outcome, period):
    ci = res.conf_int()
    rows = []
    for key, factor in FACTORS:
        prefix = f"C({key}, Treatment({REF[key]!r}))[T."
        terms = [t for t in res.params.index if t.startswith(prefix)]
        if not terms:
            continue
        rows.append((factor, str(REF[key]), True, 1.0, 1.0, 1.0, np.nan))
        for t in terms:
            rows.append((factor, t[len(prefix):-1], False, np.exp(res.params[t]),
                         np.exp(ci.loc[t, 0]), np.exp(ci.loc[t, 1]), res.pvalues[t]))
    df = pd.DataFrame(rows, columns=["factor", "level", "is_reference", "irr", "ci_low", "ci_high", "p_value"])
    df["level_label"] = np.where(df.factor == "Occupational category", df.level.map(OCC).fillna(df.level), df.level)
    df.insert(0, "period", period)
    df.insert(0, "outcome", outcome)
    return df


def observed_vs_expected(res, design_info, resh):
    """Project Baseline rates (FY2024 year effect) onto Reshaping exposure."""
    new = resh.assign(fy=EXPECTED_FY)
    X = build_design_matrices([design_info], new, return_type="dataframe")[0]
    return np.asarray(res.predict(X, exposure=new.py.values))


# ------------------------------------------------------------------ descriptive pieces

def tenure_curve():
    if not DB.exists():
        print("    warehouse not found; tenure curve skipped (committed CSV unchanged)", flush=True)
        return None
    con = duckdb.connect(str(DB))
    os.chdir(ROOT)
    con.execute((ROOT / "sql" / "03_02_bands_and_mappings.sql").read_text(encoding="utf-8"))
    df = con.sql(f"""
    WITH h AS (
        SELECT least(floor(los_years), 40)::INT AS los_year,
               appointment_type(tenure_group, schedule_group, grade_band) = 'Permanent' AS permanent,
               count(*) / 12.0 AS py
        FROM emp WHERE month BETWEEN DATE '{BASELINE[0]}' AND DATE '{BASELINE[1]}' AND los_years IS NOT NULL
        GROUP BY ALL),
    s AS (
        SELECT least(floor(los_years), 40)::INT AS los_year,
               appointment_type(tenure_group, schedule_group, grade_band) = 'Permanent' AS permanent,
               count_if(sep_group = 'Quit') AS quits,
               count_if(sep_group LIKE 'Retirement%') AS retirements,
               count_if(is_voluntary) AS voluntary,
               count_if(NOT is_transfer_out) AS all_federal_wide
        FROM sep WHERE in_window AND event_month <= DATE '{BASELINE[1]}' AND los_years IS NOT NULL
        GROUP BY ALL)
    SELECT * FROM h LEFT JOIN s USING (los_year, permanent)""").df().fillna(0)
    con.close()
    out = []
    for pop, d in (("All employees", df), ("Permanent", df[df.permanent])):
        g = d.groupby("los_year")[["py", "quits", "retirements", "voluntary", "all_federal_wide"]].sum()
        for m in ("quits", "retirements", "voluntary", "all_federal_wide"):
            out.append(pd.DataFrame({"population": pop, "measure": m, "los_year": g.index,
                                     "separations": g[m].values, "person_years": g.py.round(1).values,
                                     "rate_pct": (100 * g[m] / g.py).round(2).values}))
    return pd.concat(out, ignore_index=True)


def pay_gap(con):
    """Leaver vs. workforce salary, Baseline, pay population (D16)."""
    seg = con.sql(f"""
    WITH wf AS (
        SELECT grade_band, occ_cat_code, los_band, sum(salary_sum) AS wf_sum, sum(salary_n) AS wf_n
        FROM fact_headcount WHERE month BETWEEN DATE '{BASELINE[0]}' AND DATE '{BASELINE[1]}' GROUP BY ALL),
    lv AS (
        SELECT grade_band, occ_cat_code, los_band,
               sum(f.salary_sum) FILTER (WHERE k.is_voluntary) AS vol_sum, sum(f.salary_n) FILTER (WHERE k.is_voluntary) AS vol_n,
               sum(f.salary_sum) FILTER (WHERE k.counts_federal_wide) AS all_sum,
               sum(f.salary_n) FILTER (WHERE k.counts_federal_wide) AS all_n
        FROM fact_separations f JOIN dim_separation_category k USING (sep_group)
        WHERE month BETWEEN DATE '{BASELINE[0]}' AND DATE '{BASELINE[1]}' GROUP BY ALL)
    SELECT * FROM wf JOIN lv USING (grade_band, occ_cat_code, los_band)
    WHERE grade_band <> 'Unknown' AND occ_cat_code <> 'U' AND los_band <> 'Unknown' AND wf_n > 0""").df().fillna(0)

    summary, segments = [], []
    for who, s_col, n_col in (("Voluntary leavers", "vol_sum", "vol_n"), ("All leavers (federal-wide)", "all_sum", "all_n")):
        raw = seg[s_col].sum() / seg[n_col].sum() - seg.wf_sum.sum() / seg.wf_n.sum()
        row = {"leavers": who, "leaver_n": int(seg[n_col].sum()),
               "avg_leaver_salary": round(seg[s_col].sum() / seg[n_col].sum()),
               "avg_workforce_salary": round(seg.wf_sum.sum() / seg.wf_n.sum()), "raw_gap": round(raw)}
        for name, keys in (("gap_within_grade_occ", ["grade_band", "occ_cat_code"]),
                           ("gap_within_grade_occ_los", ["grade_band", "occ_cat_code", "los_band"])):
            g = seg.groupby(keys)[[s_col, n_col, "wf_sum", "wf_n"]].sum()
            g = g[g[n_col] > 0]
            gap_s = g[s_col] / g[n_col] - g.wf_sum / g.wf_n
            row[name] = round(float((gap_s * g[n_col]).sum() / g[n_col].sum()))
            if name == "gap_within_grade_occ":
                d = g.reset_index().assign(leavers=who, leaver_n=g[n_col].values,
                                           avg_leaver_salary=(g[s_col] / g[n_col]).round().values,
                                           avg_workforce_salary=(g.wf_sum / g.wf_n).round().values)
                d["gap"] = d.avg_leaver_salary - d.avg_workforce_salary
                d["gap_pct"] = (100 * d.gap / d.avg_workforce_salary).round(1)
                d["occ_cat"] = d.occ_cat_code.map(OCC)
                segments.append(d[["leavers", "grade_band", "occ_cat_code", "occ_cat", "leaver_n",
                                   "avg_leaver_salary", "avg_workforce_salary", "gap", "gap_pct"]])
        summary.append(row)
    return pd.DataFrame(summary), pd.concat(segments, ignore_index=True)


# ------------------------------------------------------------------ charts

def layout(fig, title, subtitle, **kw):
    fig.update_layout(title=dict(text=f"{title}<br><sup>{subtitle}</sup>", font=dict(color=TEXT, size=16)),
                      template="plotly_white", font=dict(color=TEXT_2), margin=dict(t=90), **kw)


def chart_forest(irr):
    d = irr[(irr.period == "Baseline") & (~irr.factor.isin(["Agency", "Fiscal year"]))].copy()
    d["row"] = [f"{f}: {l}" + (" (reference)" if ref else "")
                for f, l, ref in zip(d.factor, d.level_label, d.is_reference)]
    rows = list(d[d.outcome == "voluntary"].row.drop_duplicates())[::-1]   # top of chart = first row
    fig = go.Figure()
    for outcome, color, name, off in (("voluntary", BLUE, "Voluntary", 0.18), ("all", ORANGE, "All (federal-wide)", -0.18)):
        x = d[d.outcome == outcome].copy()
        x = x.set_index("row").loc[rows[::-1]]
        y = [rows.index(r) + off for r in x.index]
        fig.add_trace(go.Scatter(
            x=x.irr, y=y, mode="markers", name=name, marker=dict(color=color, size=8, symbol="circle"),
            error_x=dict(type="data", symmetric=False, array=x.ci_high - x.irr, arrayminus=x.irr - x.ci_low,
                         color=color, thickness=2, width=0),
            customdata=np.stack([x.index, x.ci_low, x.ci_high], axis=1),
            hovertemplate="%{customdata[0]}<br>IRR %{x:.2f} (95% CI %{customdata[1]:.2f}-%{customdata[2]:.2f})"
                          f"<extra>{name}</extra>"))
    fig.add_vline(x=1, line_color="#bdbdbd", line_width=1)
    layout(fig, "Separation rate ratios by employee characteristic, Baseline (Oct 2017 - Dec 2024)",
           "Negative binomial model with agency and fiscal-year controls; bars are 95% CIs (agency-clustered). "
           "Reference levels at 1.0. Associations, not causes.",
           xaxis=dict(type="log", title="Incidence rate ratio (log scale)", gridcolor=GRID,
                      tickvals=[0.5, 0.75, 1, 1.5, 2, 3, 5]),
           yaxis=dict(tickvals=list(range(len(rows))), ticktext=rows, gridcolor=GRID),
           legend=dict(orientation="h", y=-0.08, x=0), height=900)
    return fig


def chart_tenure(curve):
    d = curve[curve.population == "Permanent"]
    fig = go.Figure()
    for m, color, name in (("quits", BLUE, "Quits"), ("retirements", ORANGE, "Retirements")):
        x = d[d.measure == m]
        fig.add_trace(go.Scatter(x=x.los_year, y=x.rate_pct, name=name, mode="lines+markers",
                                 line=dict(color=color, width=2), marker=dict(size=6),
                                 hovertemplate="%{x} years of service: %{y:.1f}% a year<extra>" + name + "</extra>"))
        # direct labels instead of a legend: quits at their year-0 peak, retirements near the right end
        pt = x.iloc[0] if m == "quits" else x.iloc[-2]
        fig.add_annotation(x=pt.los_year, y=pt.rate_pct, text=name, showarrow=False, xanchor="left",
                           xshift=10, font=dict(color=color, size=13))
    layout(fig, "When permanent employees leave: annual rate by years of service, Baseline",
           "Separations per 100 person-years, Oct 2017 - Dec 2024. 40 = 40 or more years.",
           xaxis=dict(title="Completed years of service", gridcolor=GRID, dtick=5),
           yaxis=dict(title="Annual rate (%)", gridcolor=GRID, rangemode="tozero"),
           hovermode="x unified", showlegend=False)
    return fig


def chart_excess(oe):
    d = oe[(oe.outcome == "voluntary") & (oe.dimension == "Age band")]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=d.level, y=d.ratio, name="Including DRP", marker_color=BLUE,
                         hovertemplate="%{x}: %{y:.2f}x expected<extra>Including DRP</extra>"))
    fig.add_trace(go.Bar(x=d.level, y=d.ratio_excl_drp, name="Excluding DRP", marker_color=NEUTRAL,
                         hovertemplate="%{x}: %{y:.2f}x expected<extra>Excluding DRP</extra>"))
    fig.add_hline(y=1, line_color="#bdbdbd", line_width=1)
    layout(fig, "Reshaping voluntary separations vs. what Baseline patterns predict, by age",
           "Observed / expected, Jan 2025 - Apr 2026. Expected = Baseline model at FY2024 rates applied to Reshaping headcount.",
           yaxis=dict(title="Observed / expected", gridcolor=GRID, rangemode="tozero"),
           xaxis=dict(title="Age band"), barmode="group", bargap=0.3, legend=dict(orientation="h", y=-0.15, x=0))
    return fig


def chart_pay(summary):
    labels = ["Raw gap", "Within grade band x occupation", "Within grade x occupation x tenure"]
    cols = ["raw_gap", "gap_within_grade_occ", "gap_within_grade_occ_los"]
    fig = go.Figure()
    for (_, r), color in zip(summary.iterrows(), (BLUE, ORANGE)):
        fig.add_trace(go.Bar(x=labels, y=[r[c] for c in cols], name=r.leavers, marker_color=color,
                             text=[("−" if r[c] < 0 else "") + f"${abs(r[c]):,.0f}" for c in cols],
                             textposition="outside",
                             hovertemplate="%{x}: %{y:$,.0f}<extra>" + r.leavers + "</extra>"))
    fig.add_hline(y=0, line_color="#bdbdbd", line_width=1)
    layout(fig, "Leaver vs. workforce average salary: most of the raw gap is who leaves",
           "Baseline, pay-population agencies (D16). Within-segment gaps weight each segment by its leavers. Descriptive only.",
           yaxis=dict(title="Leaver minus workforce salary ($)", gridcolor=GRID, tickformat="$,.0f"),
           barmode="group", bargap=0.35, legend=dict(orientation="h", y=-0.15, x=0))
    return fig


# ------------------------------------------------------------------ main

def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    MODELS.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    lines = []

    def log(title, df):
        block = f"\n--- {title}\n{df.to_string(index=False)}"
        print(block, flush=True)
        lines.append(block)

    con = connect_facts()
    print("--- loading cells", flush=True)
    base, lost_b = load_cells(con, *BASELINE)
    resh, lost_r = load_cells(con, *RESHAPING, by_fy=False)
    # average headcount over the Baseline = person-years / years in the period (87 months)
    years = len(pd.date_range(*BASELINE, freq="MS")) / 12
    size = base.groupby("agency_code").py.sum() / years
    big = set(size[size >= MIN_AGENCY_HC].index)
    for d in (base, resh):
        d["agency"] = np.where(d.agency_code.isin(big), d.agency_code, "Other")
    log("cells used and separations dropped (federal-wide)", pd.DataFrame([
        {"period": "Baseline", "cells": len(base), "person_years": round(base.py.sum()), "separations_used": int(base.sep_fw.sum()),
         "dropped_no_exposure": int(lost_b.no_exposure), "dropped_unknown_band": int(lost_b.unknown_band),
         "dropped_pct": round(100 * (lost_b.no_exposure + lost_b.unknown_band) / lost_b.total, 2)},
        {"period": "Reshaping", "cells": len(resh), "person_years": round(resh.py.sum()), "separations_used": int(resh.sep_fw.sum()),
         "dropped_no_exposure": int(lost_r.no_exposure), "dropped_unknown_band": int(lost_r.unknown_band),
         "dropped_pct": round(100 * (lost_r.no_exposure + lost_r.unknown_band) / lost_r.total, 2)}]))
    print(f"    agencies modeled separately: {len(big)} (>= {MIN_AGENCY_HC:,} average headcount); others pooled", flush=True)

    print("--- fitting models", flush=True)
    irrs, metas, oe_rows = [], [], []
    for outcome, (ycol, desc) in OUTCOMES.items():
        for period, d, with_fy in (("Baseline", base, True), ("Reshaping", resh, False)):
            label = f"nb_{outcome}_{period.lower()}"
            res, dinfo, meta = fit_model(d, ycol, with_fy, label)
            meta["outcome"], meta["period"] = desc, period
            metas.append(meta)
            irrs.append(irr_table(res, outcome, period))
            (MODELS / f"{label}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
            res.remove_data()
            with open(MODELS / f"{label}.pkl", "wb") as fh:
                pickle.dump(res, fh)
            if period == "Baseline":
                r = resh.assign(expected=observed_vs_expected(res, dinfo, resh))
                xd = ycol + "_xdrp"
                for dim, col in (("Age band", "age_band"), ("Length of service", "los_band"),
                                 ("Grade band", "grade_band"), ("Occupational category", "occ_cat_code"),
                                 ("Appointment type", "appointment_type"), ("Agency", "agency"), ("Total", None)):
                    g = (r.assign(_all="All") .groupby(col or "_all")[[ycol, xd, "expected"]].sum()).reset_index()
                    g.columns = ["level", "observed", "observed_excl_drp", "expected"]
                    g.insert(0, "dimension", dim)
                    g.insert(0, "outcome", outcome)
                    oe_rows.append(g)

    irr = pd.concat(irrs, ignore_index=True)
    irr = pd.concat([sort_levels(g, "factor", "level_label") for _, g in irr.groupby(["outcome", "period"], sort=False)],
                    ignore_index=True)
    oe = pd.concat(oe_rows, ignore_index=True)
    oe["level"] = np.where(oe.dimension == "Occupational category", oe.level.map(OCC).fillna(oe.level), oe.level)
    oe = pd.concat([sort_levels(g, "dimension", "level") for _, g in oe.groupby("outcome", sort=False)], ignore_index=True)
    oe["expected"] = oe.expected.round(0)
    oe["ratio"] = (oe.observed / oe.expected).round(2)
    oe["ratio_excl_drp"] = (oe.observed_excl_drp / oe.expected).round(2)
    irr.round({"irr": 3, "ci_low": 3, "ci_high": 3, "p_value": 5}).to_csv(P / "model_irr.csv", index=False)
    oe.to_csv(P / "model_reshaping_observed_expected.csv", index=False)
    log("model diagnostics", pd.DataFrame(metas)[["model", "n_cells", "events", "alpha", "poisson_pearson_dispersion",
                                                   "cameron_trivedi_t", "nb_pearson_dispersion", "aic_poisson", "aic_nb", "converged"]])
    show = irr[~irr.factor.isin(["Agency", "Fiscal year"]) & ~irr.is_reference]
    log("rate ratios, Baseline vs. Reshaping (IRR [95% CI])", show.assign(
        v=[f"{a:.2f} [{b:.2f}-{c:.2f}]" for a, b, c in zip(show.irr, show.ci_low, show.ci_high)])
        .pivot_table(index=["factor", "level_label"], columns=["outcome", "period"], values="v", aggfunc="first")
        .reset_index())
    log("fiscal-year effects, Baseline", irr[(irr.factor == "Fiscal year") & (irr.period == "Baseline")]
        [["outcome", "level", "irr", "ci_low", "ci_high"]].round(3))
    log("Reshaping observed vs. expected (Baseline model, FY2024 rates)",
        oe[oe.dimension.isin(["Total", "Age band", "Length of service", "Appointment type"])])

    print("--- tenure curve", flush=True)
    curve = tenure_curve()
    if curve is not None:
        curve.to_csv(P / "model_tenure_curve.csv", index=False)
    curve = pd.read_csv(P / "model_tenure_curve.csv")
    log("tenure curve, permanent employees (rate % a year, selected years)",
        curve[(curve.population == "Permanent") & curve.los_year.isin([0, 1, 2, 3, 5, 10, 15, 20, 25, 30, 35, 40])]
        .pivot_table(index="los_year", columns="measure", values="rate_pct").reset_index())

    print("--- pay and retention", flush=True)
    pay_summary, pay_seg = pay_gap(con)
    pay_summary.to_csv(P / "model_pay_gap_summary.csv", index=False)
    pay_seg.to_csv(P / "model_pay_gap_segments.csv", index=False)
    log("leaver vs. workforce salary, Baseline (pay population)", pay_summary)

    print("--- charts", flush=True)
    charts = {"forest_rate_ratios": chart_forest(irr), "tenure_curve": chart_tenure(curve),
              "reshaping_excess_by_age": chart_excess(oe), "pay_gap": chart_pay(pay_summary)}
    for name, fig in charts.items():
        fig.write_html(OUT / f"{name}.html", include_plotlyjs="cdn")
    for name in ("forest_rate_ratios", "tenure_curve", "pay_gap"):   # README / PDF figures (D10)
        h = 900 if name == "forest_rate_ratios" else 560
        charts[name].write_image(OUT / f"{name}.png", width=1100, height=h, scale=2)

    (OUT / "model_summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n=== Stage 06 complete in {time.time() - t0:.0f}s; summary saved to reports/model/model_summary.txt")


if __name__ == "__main__":
    main()
