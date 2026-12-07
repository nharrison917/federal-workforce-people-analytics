# -*- coding: utf-8 -*-
"""Stage 01: download OPM FWD Parquet files for the analysis window.

- Resolves the CURRENT version of each dataset/month from the live API listing.
- Skips files already present whose size and sha256 match the manifest.
- Downloads to a .part file and renames on success (no silent truncation).
- Retries with exponential backoff on HTTP 429/5xx and network errors; falls
  back to ranged (chunked) GETs if a full GET keeps failing.
- Opens every file with pyarrow and records the row count in the manifest.

Usage:  python src/01_download.py [--dry-run]
"""
import argparse
import csv
import hashlib
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq
import requests

API = "https://data.opm.gov/api/v1/files"
HEADERS = {"User-Agent": "fwd-people-analytics/0.1 (portfolio project)"}
ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
MANIFEST = RAW / "manifest.csv"

# Analysis window (PLAN.md D2). Employment starts one month earlier so the
# first analysis month has a prior-month headcount for averages/flow checks.
WINDOW = {
    "employment": ("2017-09", "2026-08"),
    "accessions": ("2017-10", "2026-08"),
    "separations": ("2017-10", "2026-08"),
}
CHUNK = 20 * 1024 * 1024        # ranged fallback chunk size (under the 25 MB cap)
MAX_TRIES = 6
POLITE_DELAY = 1.0              # seconds between file downloads
FIELDS = ["dataset", "ym", "version", "publish_date", "filename", "bytes",
          "sha256", "rows", "downloaded_at"]


def log(msg: str) -> None:
    print(msg, flush=True)


def get_with_retry(session, url, **kw):
    """GET with exponential backoff on 429/5xx and connection errors."""
    for attempt in range(1, MAX_TRIES + 1):
        try:
            r = session.get(url, timeout=300, **kw)
            if r.status_code in (429, 500, 502, 503, 504):
                wait = int(r.headers.get("Retry-After", 0)) or 2 ** attempt
                log(f"    HTTP {r.status_code}, retry {attempt}/{MAX_TRIES} in {wait}s")
                time.sleep(wait)
                continue
            r.raise_for_status()
            return r
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError) as e:
            wait = 2 ** attempt
            log(f"    {type(e).__name__}, retry {attempt}/{MAX_TRIES} in {wait}s")
            time.sleep(wait)
    raise RuntimeError(f"giving up after {MAX_TRIES} tries: {url}")


def current_files(session):
    """Return list of dicts for current versions within the window."""
    wanted = []
    for ds, (start, end) in WINDOW.items():
        listing = get_with_retry(session, f"{API}/{ds}").json()
        cur = [f for f in listing if f["current"]
               and start <= f"{f['year']}-{f['month']}" <= end]
        cur.sort(key=lambda f: (f["year"], f["month"]))
        log(f"--- {ds}: {len(cur)} current files in {start}..{end}")
        for f in cur:
            wanted.append({"dataset": ds, "year": f["year"], "month": f["month"],
                           "ym": f"{f['year']}-{f['month']}", "version": f["version"],
                           "publish_date": f["publishDate"],
                           "filename": f"{f['filename']}.parquet"})
    return wanted


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(session, url: str, dest: Path) -> None:
    part = dest.with_suffix(dest.suffix + ".part")
    try:
        r = get_with_retry(session, url, stream=True)
        expected = int(r.headers.get("Content-Length", 0))
        with part.open("wb") as fh:
            for block in r.iter_content(1 << 20):
                fh.write(block)
        if expected and part.stat().st_size != expected:
            raise IOError(f"size mismatch {part.stat().st_size} != {expected}")
    except Exception as e:  # fall back to ranged chunks
        log(f"    full GET failed ({e}); trying ranged download")
        probe = get_with_retry(session, url, headers={"Range": "bytes=0-0"})
        total = int(probe.headers["Content-Range"].split("/")[-1])
        with part.open("wb") as fh:
            for start in range(0, total, CHUNK):
                stop = min(start + CHUNK, total) - 1
                rr = get_with_retry(session, url, headers={"Range": f"bytes={start}-{stop}"})
                fh.write(rr.content)
        if part.stat().st_size != total:
            raise IOError(f"ranged size mismatch {part.stat().st_size} != {total}")
    part.replace(dest)


def load_manifest():
    if not MANIFEST.exists():
        return {}
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        return {row["filename"]: row for row in csv.DictReader(fh)}


def save_manifest(rows: dict) -> None:
    tmp = MANIFEST.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        for k in sorted(rows, key=lambda k: (rows[k]["dataset"], rows[k]["ym"])):
            w.writerow({f: rows[k].get(f, "") for f in FIELDS})
    tmp.replace(MANIFEST)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="list files, download nothing")
    args = ap.parse_args()

    session = requests.Session()
    session.headers.update(HEADERS)
    wanted = current_files(session)
    manifest = load_manifest()
    log(f"=== {len(wanted)} files wanted; {len(manifest)} already in manifest")
    if args.dry_run:
        return 0

    t0, fetched, skipped, failed = time.time(), 0, 0, []
    for i, f in enumerate(wanted, 1):
        dest = RAW / f["dataset"] / f["filename"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        prev = manifest.get(f["filename"])
        tag = f"[{i}/{len(wanted)}] {f['filename']}"

        if dest.exists():
            size = dest.stat().st_size
            if prev and int(prev["bytes"]) == size and prev["sha256"] == sha256_of(dest):
                skipped += 1
                continue
            log(f"{tag}: on disk but not verified in manifest; re-checking")
        else:
            url = f"{API}/{f['dataset']}/{f['year']}/{f['month']}/{f['version']}/download"
            try:
                download(session, url, dest)
            except Exception as e:
                log(f"{tag}: FAILED ({e})")
                failed.append(f["filename"])
                continue
            fetched += 1
            time.sleep(POLITE_DELAY)

        try:
            rows = pq.ParquetFile(dest).metadata.num_rows
        except Exception as e:
            log(f"{tag}: unreadable parquet ({e}); deleting so a re-run retries it")
            dest.unlink()
            failed.append(f["filename"])
            continue
        manifest[f["filename"]] = {**f, "bytes": dest.stat().st_size, "sha256": sha256_of(dest),
                                   "rows": rows,
                                   "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        save_manifest(manifest)  # save after every file so a crash loses nothing
        log(f"{tag}: {dest.stat().st_size / 1e6:6.1f} MB, {rows:>9,} rows")

    # Flag files on disk that are no longer the current version
    current_names = {f["filename"] for f in wanted}
    stale = [p.name for p in RAW.glob("*/*.parquet") if p.name not in current_names]
    log(f"\n=== done in {time.time() - t0:.0f}s: fetched {fetched}, skipped {skipped}, failed {len(failed)}")
    if stale:
        log(f"    {len(stale)} superseded files on disk (not used): {stale[:5]}")
    if failed:
        log(f"    FAILED: {failed}  -- re-run to retry")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
