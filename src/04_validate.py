# -*- coding: utf-8 -*-
"""Stage 04: validation. Runs sql/04_*.sql against the warehouse, exports the
results to reports/validation/, prints a summary, and draws two charts.

Order: sql/03_02 first (re-creates the rule macros, e.g. fiscal_year, without
touching data), then 04_01 flow reconciliation, 04_02 integrity checks, and
04_03 definition sensitivity. Results feed docs/validation_log.md.

Usage:  python src/04_validate.py      (needs data/interim/fwd.duckdb from Stage 03)
"""
import os
import time
from pathlib import Path

import duckdb
import plotly.graph_objects as go

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "interim" / "fwd.duckdb"
OUT = ROOT / "reports" / "validation"
SQL_FILES = [ROOT / "sql" / "03_02_bands_and_mappings.sql"] + sorted((ROOT / "sql").glob("04_*.sql"))

EXPORTS = ["rec_flow_govt", "rec_flow_agency", "rec_gap_flags", "chk_results", "chk_dup_spikes",
           "chk_hc_jumps", "sens_rates_fy", "sens_rates_agency"]

# Months for the manual check against OPM's Table Builder (see validation_log.md, check E4):
# a frozen Baseline month, the DRP peak, and a recent Reshaping month.
LOOKUP_MONTHS = ["2024-09-01", "2025-09-01", "2026-03-01"]

# Reference palette (dataviz skill), categorical slots 1-2, validated as an adjacent pair.
BLUE, ORANGE = "#257de0", "#f47230"
TEXT, TEXT_2, GRID, SHADE = "#191919", "#666666", "#e6e6e6", "#f2f2f2"
NEUTRAL = "#9c9c9c"  # residual / unexplained, kept out of the categorical hues


def main() -> None:
    os.chdir(ROOT)  # seed CSV paths in the SQL are relative to the project root
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB))
    con.execute("SET preserve_insertion_order = false")
    con.execute(f"SET temp_directory = '{(DB.parent / 'tmp').as_posix()}'")

    t0 = time.time()
    for f in SQL_FILES:
        t = time.time()
        print(f"--- running {f.name}", flush=True)
        con.execute(f.read_text(encoding="utf-8"))
        print(f"    done in {time.time() - t:.0f}s", flush=True)
    print(f"=== SQL complete in {time.time() - t0:.0f}s", flush=True)

    for name in EXPORTS:
        con.sql(f"SELECT * FROM {name} ORDER BY ALL").df().to_csv(OUT / f"{name}.csv", index=False)  # stable diffs
    print(f"=== exported {len(EXPORTS)} tables to reports/validation/", flush=True)

    lines = []

    def out(title, sql):
        df = con.sql(sql).df()
        block = f"\n--- {title}\n{df.to_string(index=False)}"
        print(block, flush=True)
        lines.append(block)
        return df

    # Nov 2017 onward: the Oct 2017 lag-model value depends on Sep 2017 events,
    # which the window holds only partially (late reports).
    out("1. flow reconciliation, government-wide (months from Nov 2017)", """
        SELECT period_of(month) AS period, count(*) AS n_months,
               round(avg(abs(gap))) AS mae_effective, round(avg(abs(gap_file))) AS mae_file,
               round(avg(abs(gap_lag))) AS mae_lag_model,
               round(100 * avg(abs(gap) / hc_prev), 3) AS mae_effective_pct_of_hc,
               sum(gap) AS cumulative_gap
        FROM rec_flow_govt WHERE month >= DATE '2017-11-01'
        GROUP BY 1 ORDER BY min(month)""")
    out("1. cumulative gap vs. flows, whole window", """
        SELECT sum(gap) AS cumulative_gap, sum(sep) AS separations, sum(acc) AS accessions,
               round(100 * sum(gap) / sum(sep), 2) AS gap_pct_of_separations
        FROM rec_flow_govt WHERE month >= DATE '2017-10-01'""")
    out("1. agency-months within tolerance (agencies with >= 1,000 staff)", """
        SELECT period_of(month) AS period, count(*) AS agency_months,
               round(100 * avg((abs(gap) <= 0.005 * hc_prev)::INT), 1) AS pct_within_0_5pct,
               round(100 * avg((abs(gap) <= 0.01 * hc_prev)::INT), 1) AS pct_within_1pct,
               round(100 * avg((abs(gap) <= 0.01 * hc_prev OR abs(gap_lag) <= 0.01 * hc_prev)::INT), 1)
                   AS pct_within_1pct_either_basis
        FROM rec_flow_agency WHERE month >= DATE '2017-10-01' AND hc_prev >= 1000
        GROUP BY 1 ORDER BY min(month)""")
    out("1. flagged agency-months by mechanism (|gap| > 100 and > 1% of headcount)", """
        SELECT mechanism, count(*) AS agency_months, sum(abs(gap)) AS abs_gap,
               round(100 * sum(abs(gap)) / sum(sum(abs(gap))) OVER (), 1) AS pct_of_flagged_gap
        FROM rec_gap_flags GROUP BY 1 ORDER BY abs_gap DESC""")
    out("1. largest unexplained agency-months", """
        SELECT agency_code, strftime(month, '%Y-%m') AS month, hc_prev, gap, gap_pct
        FROM rec_gap_flags WHERE mechanism = 'Unexplained' ORDER BY abs(gap) DESC LIMIT 10""")
    out("3. integrity checks", "SELECT check_id, check_name, value, threshold, status FROM chk_results")
    out("3. duplicate spikes", "SELECT ym, sub, n_rows, dup_rows, excess_dups FROM chk_dup_spikes")
    out("4. definition sensitivity by fiscal year (annualized %, FY2026 = 11 months)", """
        SELECT fy, n_months, avg_hc, sep_rate_agency_view, sep_rate_federal_wide, d4_diff_pts,
               vol_rate, vol_rate_excl_drp, sep_rate_file_basis, d18_diff_pts,
               hire_rate_agency_view, hire_rate_federal_wide
        FROM sens_rates_fy""")
    out("4. agency ranking under D4 (agencies with >= 1,000 staff)", """
        SELECT fy, count(*) AS agencies, round(corr(rank_agency_view, rank_federal_wide), 3) AS rank_corr,
               max(abs(rank_change)) AS max_rank_shift, round(avg(abs(rank_change)), 1) AS mean_rank_shift
        FROM sens_rates_agency GROUP BY 1 ORDER BY 1""")
    out("4. largest D4 rank shifts, FY2024", """
        SELECT agency_code, left(agency, 34) AS agency, avg_hc, transfer_share_pct,
               rate_agency_view, rate_federal_wide, rank_agency_view, rank_federal_wide
        FROM sens_rates_agency WHERE fy = 2024 ORDER BY abs(rank_change) DESC LIMIT 6""")

    months = ", ".join(f"DATE '{m}'" for m in LOOKUP_MONTHS)
    lookup = out("E4. our figures for the manual Table Builder check", f"""
        SELECT strftime(month, '%Y-%m') AS month, hc AS employment,
               sep AS separations_effective_month, sep_file AS separations_file_month,
               acc AS accessions_effective_month, acc_file AS accessions_file_month
        FROM rec_flow_govt WHERE month IN ({months}) ORDER BY month""")
    lookup.to_csv(OUT / "external_lookup_table_builder.csv", index=False)

    (OUT / "validation_summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    charts(con)
    print("\n=== summary saved to reports/validation/validation_summary.txt")
    con.close()


def charts(con) -> None:
    g = con.sql("""SELECT month, gap, gap_lag, hc_prev FROM rec_flow_govt
                   WHERE month >= DATE '2017-11-01' ORDER BY month""").df()
    fig = go.Figure()
    for x0, x1, label in [("2024-12-16", "2026-04-16", "Reshaping"), ("2026-04-16", "2026-08-16", "After")]:
        fig.add_vrect(x0=x0, x1=x1, fillcolor=SHADE, line_width=0, layer="below",
                      annotation_text=label, annotation_position="top left",
                      annotation_font=dict(color=TEXT_2, size=12))
    fig.add_hline(y=0, line_color="#bdbdbd", line_width=1)
    fig.add_trace(go.Scatter(x=g.month, y=g.gap, name="Effective month (D18)", mode="lines",
                             line=dict(color=BLUE, width=2),
                             hovertemplate="%{y:,.0f}<extra>Effective month</extra>"))
    fig.add_trace(go.Scatter(x=g.month, y=g.gap_lag, name="Month-end lag model", mode="lines",
                             line=dict(color=ORANGE, width=2),
                             hovertemplate="%{y:,.0f}<extra>Month-end lag model</extra>"))
    fig.update_layout(
        title=dict(text="Headcount not explained by recorded flows, government-wide<br>"
                        "<sup>gap = headcount(t) - [headcount(t-1) + accessions(t) - separations(t)]. "
                        "The lag model moves retirements and DRP exits to the following month.</sup>",
                   font=dict(color=TEXT, size=16)),
        template="plotly_white", hovermode="x unified", font=dict(color=TEXT_2),
        yaxis=dict(title="Employees", gridcolor=GRID, zeroline=False, tickformat=","),
        xaxis=dict(gridcolor=GRID, hoverformat="%b %Y"),
        legend=dict(orientation="h", y=-0.12, x=0), margin=dict(t=90, r=30),
    )
    fig.add_annotation(x="2025-09-01", y=92348, text="Sep 2025: DRP exits effective Sep 30",
                       showarrow=True, arrowhead=0, ax=-170, ay=45, font=dict(color=TEXT, size=11))
    fig.add_annotation(x="2025-02-01", y=-26782, text="Feb 2025: dips, recovers in Mar",
                       showarrow=True, arrowhead=0, ax=-120, ay=10, font=dict(color=TEXT, size=11))
    fig.write_html(OUT / "flow_gap_govt.html", include_plotlyjs="cdn")

    m = con.sql("""SELECT mechanism, sum(abs(gap)) AS abs_gap, count(*) AS n FROM rec_gap_flags
                   GROUP BY 1 ORDER BY abs_gap""").df()
    total = m.abs_gap.sum()
    fig2 = go.Figure(go.Bar(
        x=m.abs_gap, y=m.mechanism, orientation="h",
        marker=dict(color=[NEUTRAL if k == "Unexplained" else BLUE for k in m.mechanism]),
        text=[f"{100 * v / total:.0f}%" if v / total >= 0.005 else "<1%" for v in m.abs_gap],
        textposition="outside",
        textfont=dict(color=TEXT_2), customdata=m.n,
        hovertemplate="%{y}<br>%{x:,.0f} employees across %{customdata} agency-months<extra></extra>"))
    fig2.update_layout(
        title=dict(text="What explains large agency-month reconciliation gaps<br>"
                        "<sup>Absolute gap in agency-months where |gap| > 100 and > 1% of headcount, Oct 2017 - Aug 2026</sup>",
                   font=dict(color=TEXT, size=16)),
        template="plotly_white", font=dict(color=TEXT_2), bargap=0.35,
        xaxis=dict(title="Employees (sum of absolute gap)", gridcolor=GRID, tickformat=","),
        yaxis=dict(title=None), margin=dict(t=90, l=260, r=60),
    )
    fig2.write_html(OUT / "gap_mechanisms.html", include_plotlyjs="cdn")
    print("=== charts saved: reports/validation/flow_gap_govt.html, gap_mechanisms.html")


if __name__ == "__main__":
    main()
