# -*- coding: utf-8 -*-
"""Stage 05: build the Power BI star schema and export it to data/processed/.

Order: sql/03_02 (rule macros, no data), 05_01 fact and dimension tables,
05_02 checks against the warehouse and Stage 04. Then exports every fact and
dimension as Parquet, the checks to reports/aggregate/, and the KPI reference
values that Stage 07 DAX measures are hand-checked against.

Usage:  python src/05_aggregate.py   (needs the Stage 03 warehouse and Stage 04 tables)
"""
import os
import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "interim" / "fwd.duckdb"
PROCESSED = ROOT / "data" / "processed"
OUT = ROOT / "reports" / "aggregate"
SQL_FILES = [ROOT / "sql" / f for f in ("03_02_bands_and_mappings.sql", "05_01_fact_tables.sql", "05_02_fact_checks.sql")]

TABLES = ["fact_headcount", "fact_separations", "fact_accessions",
          "dim_date", "dim_agency", "dim_occupation_category", "dim_grade_band", "dim_los_band",
          "dim_age_band", "dim_appointment_type", "dim_separation_category", "dim_accession_category"]

# Reference values for docs/kpi_definitions.md and the Stage 07 measure hand-checks.
# Each row: KPI, scope, SQL returning one number. Definitions are in kpi_definitions.md.
HC = "(SELECT month, sum(headcount) AS hc FROM fact_headcount GROUP BY 1)"
SEP = "fact_separations f JOIN dim_separation_category c USING (sep_group)"
ACC = "fact_accessions f JOIN dim_accession_category c USING (acc_group)"
FY = lambda y: f"fiscal_year(month) = {y}"
AVG_HC = lambda y: f"(SELECT avg(hc) FROM {HC} WHERE {FY(y)})"
KPIS = [
    ("Headcount", "Aug 2026 (end of month)", f"SELECT hc FROM {HC} WHERE month = DATE '2026-08-01'"),
    ("Headcount", "Sep 2024 (end of month)", f"SELECT hc FROM {HC} WHERE month = DATE '2024-09-01'"),
    ("Average headcount", "FY2024", f"SELECT {AVG_HC(2024)}"),
    ("Separations", "FY2024", f"SELECT sum(separations) FROM {SEP} WHERE {FY(2024)}"),
    ("Voluntary separations", "FY2024", f"SELECT sum(separations) FROM {SEP} WHERE {FY(2024)} AND c.is_voluntary"),
    ("Voluntary separations excl. DRP", "FY2025", f"SELECT sum(separations) FROM {SEP} WHERE {FY(2025)} AND c.is_voluntary AND NOT f.is_drp"),
    ("Retirements", "FY2024", f"SELECT sum(separations) FROM {SEP} WHERE {FY(2024)} AND c.is_retirement"),
    ("Transfers out", "FY2024", f"SELECT sum(separations) FROM {SEP} WHERE {FY(2024)} AND c.is_transfer_out"),
    ("Separation rate, annual, agency view (%)", "FY2024",
     f"SELECT round(100.0 * sum(separations) / {AVG_HC(2024)}, 2) FROM {SEP} WHERE {FY(2024)}"),
    ("Separation rate, annual, federal-wide (%)", "FY2024",
     f"SELECT round(100.0 * sum(separations) / {AVG_HC(2024)}, 2) FROM {SEP} WHERE {FY(2024)} AND c.counts_federal_wide"),
    ("Voluntary separation rate, annual (%)", "FY2025",
     f"SELECT round(100.0 * sum(separations) / {AVG_HC(2025)}, 2) FROM {SEP} WHERE {FY(2025)} AND c.is_voluntary"),
    ("Voluntary separation rate excl. DRP, annual (%)", "FY2025",
     f"SELECT round(100.0 * sum(separations) / {AVG_HC(2025)}, 2) FROM {SEP} WHERE {FY(2025)} AND c.is_voluntary AND NOT f.is_drp"),
    ("Separation rate, monthly (%)", "Sep 2025",
     f"SELECT round(100.0 * sum(separations) / (SELECT hc FROM {HC} WHERE month = DATE '2025-09-01'), 2) FROM {SEP} WHERE month = DATE '2025-09-01'"),
    ("Separation rate, annualized (%)", "Sep 2025",
     f"SELECT round(100.0 * 12 * sum(separations) / (SELECT hc FROM {HC} WHERE month = DATE '2025-09-01'), 2) FROM {SEP} WHERE month = DATE '2025-09-01'"),
    ("Accessions", "FY2024", f"SELECT sum(accessions) FROM {ACC} WHERE {FY(2024)}"),
    ("New hires", "FY2024", f"SELECT sum(accessions) FROM {ACC} WHERE {FY(2024)} AND c.is_new_hire"),
    ("Hire rate, annual, agency view (%)", "FY2024",
     f"SELECT round(100.0 * sum(accessions) / {AVG_HC(2024)}, 2) FROM {ACC} WHERE {FY(2024)}"),
    ("Hire rate, annual, federal-wide (%)", "FY2024",
     f"SELECT round(100.0 * sum(accessions) / {AVG_HC(2024)}, 2) FROM {ACC} WHERE {FY(2024)} AND c.counts_federal_wide"),
    ("Net change (accessions - separations)", "FY2025",
     f"SELECT (SELECT sum(accessions) FROM fact_accessions WHERE {FY(2025)}) - (SELECT sum(separations) FROM fact_separations WHERE {FY(2025)})"),
    ("Average salary, pay population ($)", "Aug 2026",
     "SELECT round(sum(salary_sum) / sum(salary_n), 0) FROM fact_headcount WHERE month = DATE '2026-08-01'"),
    ("Average salary of leavers, pay population ($)", "FY2024",
     f"SELECT round(sum(salary_sum) / sum(salary_n), 0) FROM fact_separations WHERE {FY(2024)}"),
    ("Average salary of workforce, pay population ($)", "FY2024",
     f"SELECT round(sum(salary_sum) / sum(salary_n), 0) FROM fact_headcount WHERE {FY(2024)}"),
    ("Leaver vs. workforce salary gap ($)", "FY2024",
     f"SELECT round((SELECT sum(salary_sum) / sum(salary_n) FROM fact_separations WHERE {FY(2024)})"
     f" - (SELECT sum(salary_sum) / sum(salary_n) FROM fact_headcount WHERE {FY(2024)}), 0)"),
]


def main() -> None:
    os.chdir(ROOT)  # seed CSV paths in the SQL are relative to the project root
    PROCESSED.mkdir(parents=True, exist_ok=True)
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

    lines = []

    def out(title, df):
        block = f"\n--- {title}\n{df.to_string(index=False)}"
        print(block, flush=True)
        lines.append(block)

    print("--- exporting to data/processed/", flush=True)
    sizes = []
    for name in TABLES:
        path = PROCESSED / f"{name}.parquet"
        con.execute(f"COPY (SELECT * FROM {name}) TO '{path.as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
        n = con.sql(f"SELECT count(*) AS n FROM {name}").df().n[0]
        sizes.append((name, int(n), round(path.stat().st_size / 1e6, 2)))
    import pandas as pd
    sz = pd.DataFrame(sizes, columns=["table", "rows", "mb"])
    out(f"exported tables ({sz.mb.sum():.1f} MB total)", sz)

    checks = con.sql("SELECT * FROM chk_facts").df()
    checks.to_csv(OUT / "chk_facts.csv", index=False)
    out("fact checks", checks[["check_id", "check_name", "value", "threshold", "status"]])
    con.sql("SELECT * FROM chk_event_dup_spikes ORDER BY ALL").df().to_csv(OUT / "chk_event_dup_spikes.csv", index=False)
    rates = con.sql("SELECT * FROM chk_fact_rates_fy").df()
    rates.to_csv(OUT / "fact_rates_fy.csv", index=False)
    out("annual rates from the facts (FY2026 = 11 months, annualized)", rates)

    rows = [(k, s, con.sql(q).df().iloc[0, 0]) for k, s, q in KPIS]
    kpi = pd.DataFrame(rows, columns=["kpi", "scope", "value"])
    kpi.to_csv(OUT / "kpi_reference_values.csv", index=False)
    out("KPI reference values (Stage 07 DAX measures must reproduce these)", kpi)

    (OUT / "aggregate_summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    failed = (checks.status == "Flag").sum()
    print(f"\n=== Stage 05 complete in {time.time() - t0:.0f}s; {failed} check(s) flagged; "
          f"summary saved to reports/aggregate/aggregate_summary.txt")
    con.close()


if __name__ == "__main__":
    main()
