# -*- coding: utf-8 -*-
"""Stage 04b: reproduce three headline figures published on data.opm.gov.

Published figures (read from the static HTML of the FWD dashboards on
2026-12-08, "Data as of October 2026"):
  - "2,020,602 Federal civilian employees are currently serving"
  - "141,157" Deferred Resignation Program (DRP) takers
  - "-259,397" change in the workforce "since January 20, 2025"

Those reflect data through October 2026, past this project's window (D2 ends
Aug 2026). So this script fetches only what is needed to compare like with
like, kept apart from the analysis data:
  - Employment Sep/Oct 2026: row counts from the Parquet footer (range request)
  - Separations and Accessions Sep/Oct 2026: full files (a few MB) saved to
    data/raw/external/, never loaded into the warehouse

Output: reports/validation/external_reference.csv
Usage:  python src/04b_external_reference.py
"""
import importlib.util
import time
from pathlib import Path

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests

ROOT = Path(__file__).resolve().parents[1]
API = "https://data.opm.gov/api/v1/files"
HEADERS = {"User-Agent": "fwd-people-analytics/0.1 (portfolio project)"}
EXT = ROOT / "data" / "raw" / "external"
OUT = ROOT / "reports" / "validation" / "external_reference.csv"
EXTRA_MONTHS = ["2026-09", "2026-10"]

# Reuse the footer reader from Stage 02b (module name starts with a digit).
_spec = importlib.util.spec_from_file_location("vd", ROOT / "src" / "02b_version_drift.py")
_vd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_vd)
TailFile = _vd.TailFile

PUBLISHED = {"headcount_oct_2026": 2_020_602, "drp_takers": 141_157, "change_since_2025_01_20": -259_397}


def current(session, ds):
    listing = session.get(f"{API}/{ds}", timeout=60).json()
    return {f"{f['year']}-{f['month']}": f for f in listing if f["current"]}


def main() -> None:
    EXT.mkdir(parents=True, exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.headers.update(HEADERS)

    emp_rows = {}
    for ds in ("employment", "separations", "accessions"):
        cur = current(s, ds)
        for ym in EXTRA_MONTHS:
            f = cur.get(ym)
            if f is None:
                print(f"--- {ds} {ym}: not listed", flush=True)
                continue
            url = f"{API}/{ds}/{f['year']}/{f['month']}/{f['version']}/download"
            if ds == "employment":
                md = pq.read_metadata(pa.PythonFile(TailFile(s, url), mode="r"))
                emp_rows[ym] = md.num_rows
                print(f"--- employment {ym} v{f['version']}: {md.num_rows:,} rows (footer)", flush=True)
            else:
                dest = EXT / f"{f['filename']}.parquet"
                if not dest.exists():
                    r = s.get(url, timeout=120)
                    r.raise_for_status()
                    dest.write_bytes(r.content)
                    time.sleep(0.5)
                print(f"--- {ds} {ym} v{f['version']}: {dest.name} ({dest.stat().st_size / 1e6:.1f} MB)", flush=True)

    con = duckdb.connect(str(ROOT / "data" / "interim" / "fwd.duckdb"), read_only=True)
    ext_sep = (EXT / "separations_*.parquet").as_posix()
    ext_acc = (EXT / "accessions_*.parquet").as_posix()
    # All event records in files through Oct 2026: warehouse raw views + the two extra months.
    con.execute(f"""CREATE TEMP VIEW all_sep AS
        SELECT personnel_action_effective_date_yyyymm AS eff, drp_indicator FROM raw_sep
        UNION ALL SELECT personnel_action_effective_date_yyyymm, drp_indicator FROM read_parquet('{ext_sep}')""")
    con.execute(f"""CREATE TEMP VIEW all_acc AS
        SELECT personnel_action_effective_date_yyyymm AS eff FROM raw_acc
        UNION ALL SELECT personnel_action_effective_date_yyyymm FROM read_parquet('{ext_acc}')""")

    q = lambda sql: con.execute(sql).fetchone()[0]
    hc = {m: q(f"SELECT count(*) FROM emp WHERE month = DATE '{m}-01'") for m in ("2024-12", "2025-01")}
    drp_window = q("SELECT count_if(is_drp) FROM sep")
    drp_all = q("SELECT count_if(drp_indicator = 'Y') FROM all_sep")
    flows = {}
    for start in ("202501", "202502"):
        a = q(f"SELECT count(*) FROM all_acc WHERE eff >= '{start}'")
        sp = q(f"SELECT count(*) FROM all_sep WHERE eff >= '{start}'")
        flows[start] = a - sp

    oct26 = emp_rows.get("2026-10")
    rows = [
        ("headcount_oct_2026", "Employment rows, Oct 2026 file (footer)", oct26),
        ("drp_takers", "drp_indicator = Y, files through Aug 2026 (analysis window)", drp_window),
        ("drp_takers", "drp_indicator = Y, files through Oct 2026", drp_all),
        ("change_since_2025_01_20", "Snapshot: Oct 2026 rows - Jan 2025 rows", oct26 - hc["2025-01"] if oct26 else None),
        ("change_since_2025_01_20", "Snapshot: Oct 2026 rows - Dec 2024 rows", oct26 - hc["2024-12"] if oct26 else None),
        ("change_since_2025_01_20", "Flows: accessions - separations effective Jan 2025+, files through Oct 2026", flows["202501"]),
        ("change_since_2025_01_20", "Flows: accessions - separations effective Feb 2025+, files through Oct 2026", flows["202502"]),
    ]
    df = pd.DataFrame(rows, columns=["figure", "our_basis", "our_value"])
    df["opm_published"] = df.figure.map(PUBLISHED)
    df["diff"] = df.our_value - df.opm_published
    df["diff_pct"] = (100 * df["diff"] / df.opm_published.abs()).round(2)
    df.to_csv(OUT, index=False)
    print("\n" + df.to_string(index=False))
    print(f"\n=== saved {OUT.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
