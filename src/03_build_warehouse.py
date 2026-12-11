# -*- coding: utf-8 -*-
"""Stage 03: build the DuckDB warehouse at data/interim/fwd.duckdb.

Runs sql/03_*.sql in order (from the project root, since the SQL uses relative
paths), then prints a build summary: row counts against the manifest, band
distributions, Unknown shares, D21 imputation results, and D15 salary statuses.
The summary is also saved to reports/warehouse/build_summary.txt.

Usage:  python src/03_build_warehouse.py
"""
import os
import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "interim" / "fwd.duckdb"
SQL_FILES = sorted((ROOT / "sql").glob("03_*.sql"))
OUT = ROOT / "reports" / "warehouse"


def main() -> None:
    os.chdir(ROOT)
    DB.parent.mkdir(parents=True, exist_ok=True)
    (DB.parent / "tmp").mkdir(exist_ok=True)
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
    print(f"=== build complete in {time.time() - t0:.0f}s; db size {DB.stat().st_size / 1e9:.2f} GB")

    lines = []

    def out(title, sql):
        df = con.sql(sql).df()
        block = f"\n--- {title}\n{df.to_string(index=False)}"
        print(block, flush=True)
        lines.append(block)

    out("row counts vs manifest", """
        SELECT 'employment' AS dataset, (SELECT count(*) FROM emp) AS table_rows,
               (SELECT sum(rows::BIGINT) FROM manifest WHERE dataset = 'employment') AS manifest_rows
        UNION ALL SELECT 'separations', (SELECT count(*) FROM sep),
               (SELECT sum(rows::BIGINT) FROM manifest WHERE dataset = 'separations')
        UNION ALL SELECT 'accessions', (SELECT count(*) FROM acc),
               (SELECT sum(rows::BIGINT) FROM manifest WHERE dataset = 'accessions')""")
    out("employment: grade band (Aug 2026)", """
        SELECT grade_band, count(*) n, round(100 * n / sum(n) OVER (), 1) pct FROM emp
        WHERE month = DATE '2026-08-01' GROUP BY 1 ORDER BY n DESC""")
    out("employment: Unknown shares by field (all months)", """
        SELECT round(100 * avg((occ_cat_code = 'U')::INT), 3) occ_cat,
               round(100 * avg((grade_band = 'Unknown')::INT), 3) grade_band,
               round(100 * avg((los_band = 'Unknown')::INT), 3) los_band,
               round(100 * avg((age_band = 'Unknown')::INT), 3) age_band,
               round(100 * avg((tenure_group = 'Unknown')::INT), 3) tenure,
               round(100 * avg((schedule_group = 'Unknown')::INT), 3) schedule FROM emp""")
    out("employment: salary status (D15)", """
        SELECT salary_status, count(*) n FROM emp GROUP BY 1 ORDER BY n DESC""")
    out("employment: pay population (D16)", """
        SELECT in_pay_population, count(DISTINCT agency_code) agencies, count(*) employee_months,
               round(100 * count(*) / sum(count(*)) OVER (), 1) pct,
               round(100 * avg((salary_status = 'Redacted')::INT), 2) pct_salary_redacted
        FROM emp GROUP BY 1""")
    out("occupational category source (D21, D26), by year", """
        SELECT 'separations' tbl, year(event_month) yr, occ_cat_source, count(*) n FROM sep
        WHERE event_month >= DATE '2024-01-01' GROUP BY ALL
        UNION ALL SELECT 'employment', year(month), occ_cat_source, count(*) FROM emp GROUP BY ALL
        ORDER BY 1, 2, 3""")
    out("separations: group mapping (in window)", """
        SELECT sep_group, is_voluntary, is_transfer_out, count(*) n, count_if(is_drp) drp
        FROM sep WHERE in_window GROUP BY ALL ORDER BY n DESC""")
    out("accessions: group mapping (in window)", """
        SELECT acc_group, is_new_hire, count(*) n, count_if(is_pathways) pathways
        FROM acc WHERE in_window GROUP BY ALL ORDER BY n DESC""")
    out("events outside the analysis window (effective before Oct 2017)", """
        SELECT 'separations' ds, count_if(NOT in_window) n_outside, count_if(event_month IS NULL) n_null_month FROM sep
        UNION ALL SELECT 'accessions', count_if(NOT in_window), count_if(event_month IS NULL) FROM acc""")
    out("periods (separations in window)", """
        SELECT period, min(event_month) first, max(event_month) last, count(*) n,
               count_if(is_provisional) provisional FROM sep WHERE in_window GROUP BY 1 ORDER BY 2""")

    (OUT / "build_summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n=== summary saved to reports/warehouse/build_summary.txt")
    con.close()


if __name__ == "__main__":
    main()
