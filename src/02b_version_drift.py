# -*- coding: utf-8 -*-
"""Stage 02b: how much do FWD months change between published versions?

Reads only the Parquet FOOTER of every version (current and superseded) of every
file in the analysis window, using HTTP range requests, so row counts for ~1,270
file versions cost a few MB of traffic instead of tens of GB.

Output: reports/profile/h_version_rowcounts.csv and a printed summary of
  - maturation: row growth from v1 to current, by months between the data month and v1 publish
  - batch revisions: whether reprocessing changes old months
"""
import io
import time
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests

API = "https://data.opm.gov/api/v1/files"
HEADERS = {"User-Agent": "fwd-people-analytics/0.1 (portfolio project)"}
ROOT = Path(__file__).resolve().parents[1]
INV = ROOT / "docs" / "reference" / "api_inventory" / "inventory.csv"
OUT = ROOT / "reports" / "profile" / "h_version_rowcounts.csv"
WINDOW = ("2017-09", "2026-08")
TAIL = 256 * 1024  # bytes fetched from the end; Parquet footers here are small


class TailFile(io.RawIOBase):
    """Read-only file object serving bytes from the tail of a remote file.

    One range request fetches the last TAIL bytes; pyarrow reads the footer
    from that buffer. If a read falls before the buffer, fetch that range too.
    """

    def __init__(self, session, url):
        self.s, self.url, self.pos = session, url, 0
        r = self._get(f"bytes=-{TAIL}")
        self.size = int(r.headers["Content-Range"].split("/")[-1])
        self.buf_start, self.buf = self.size - len(r.content), r.content

    def _get(self, rng):
        for attempt in range(1, 7):
            r = self.s.get(self.url, headers={"Range": rng}, timeout=60)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 ** attempt)
                continue
            r.raise_for_status()
            return r
        raise RuntimeError(f"giving up: {self.url}")

    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos

    def seek(self, off, whence=0):
        self.pos = {0: off, 1: self.pos + off, 2: self.size + off}[whence]
        return self.pos

    def read(self, n=-1):
        n = self.size - self.pos if n < 0 else min(n, self.size - self.pos)
        if self.pos >= self.buf_start:
            i = self.pos - self.buf_start
            data = self.buf[i:i + n]
        else:
            data = self._get(f"bytes={self.pos}-{self.pos + n - 1}").content
        self.pos += len(data)
        return data


def main() -> None:
    inv = pd.read_csv(INV, dtype={"month": str, "year": str})
    inv = inv[(inv.ym >= WINDOW[0]) & (inv.ym <= WINDOW[1])].copy()
    done = pd.read_csv(OUT) if OUT.exists() else pd.DataFrame(columns=["filename"])
    todo = inv[~inv.filename.isin(done.filename)]
    print(f"=== {len(inv)} versions in window; {len(done)} already done; {len(todo)} to fetch", flush=True)

    s = requests.Session()
    s.headers.update(HEADERS)
    rows, t0 = [], time.time()
    for i, r in enumerate(todo.itertuples(), 1):
        url = f"{API}/{r.dataset}/{r.year}/{r.month}/{r.version}/download"
        try:
            md = pq.read_metadata(pa.PythonFile(TailFile(s, url), mode="r"))
            rows.append({"filename": r.filename, "dataset": r.dataset, "ym": r.ym,
                         "version": r.version, "current": r.current,
                         "publish_date": r.publishDate, "rows": md.num_rows})
        except Exception as e:
            print(f"  {r.filename}: FAILED {e}", flush=True)
        if i % 100 == 0 or i == len(todo):
            pd.concat([done, pd.DataFrame(rows)]).to_csv(OUT, index=False)
            print(f"  [{i}/{len(todo)}] {time.time() - t0:.0f}s", flush=True)
        time.sleep(0.2)

    df = pd.read_csv(OUT).sort_values(["dataset", "ym", "version"])
    df.to_csv(OUT, index=False)
    summarize(df)


def summarize(df: pd.DataFrame) -> None:
    df["publish_date"] = pd.to_datetime(df["publish_date"]).dt.tz_localize(None)
    g = df.groupby(["dataset", "ym"])
    first = g.first()
    cur = df[df.current].set_index(["dataset", "ym"])
    m = first[["rows", "publish_date"]].rename(columns={"rows": "v1_rows", "publish_date": "v1_pub"}) \
        .join(cur[["rows", "version"]].rename(columns={"rows": "cur_rows", "version": "cur_version"}))
    m["pct_change"] = 100 * (m.cur_rows - m.v1_rows) / m.v1_rows
    month_end = pd.to_datetime(m.index.get_level_values("ym") + "-01") + pd.offsets.MonthEnd(0)
    m["lag_months_v1"] = ((m.v1_pub - month_end).dt.days / 30.4).round(1)
    m = m.reset_index()
    m.to_csv(OUT.with_name("h_version_drift_summary.csv"), index=False)

    print("\n=== v1 -> current row change, by dataset and data year")
    m["year"] = m.ym.str[:4]
    t = m.groupby(["dataset", "year"])["pct_change"].agg(["median", "min", "max"]).round(2)
    print(t.unstack(0).to_string())
    print("\n=== recent months (2025-06 onward): v1 lag and row change")
    rec = m[m.ym >= "2025-06"].pivot_table(index="ym", columns="dataset",
                                           values=["pct_change", "cur_version"]).round(2)
    print(rec.to_string())


if __name__ == "__main__":
    main()
