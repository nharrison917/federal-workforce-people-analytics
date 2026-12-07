# -*- coding: utf-8 -*-
"""Stage 00: inventory the OPM FWD API.

Calls the list endpoint for each dataset, saves the raw JSON listing, and
writes a tidy CSV of every file version plus a printed coverage summary.
No data files are downloaded here.
"""
import json
from pathlib import Path

import pandas as pd
import requests

API = "https://data.opm.gov/api/v1/files"
DATASETS = ["employment", "accessions", "separations"]
HEADERS = {"User-Agent": "fwd-people-analytics/0.1 (portfolio project)"}
OUT = Path(__file__).resolve().parents[1] / "docs" / "reference" / "api_inventory"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    frames = []
    for ds in DATASETS:
        print(f"--- listing {ds}")
        r = requests.get(f"{API}/{ds}", headers=HEADERS, timeout=60)
        r.raise_for_status()
        rows = r.json()
        (OUT / f"{ds}_listing.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
        df = pd.DataFrame(rows)
        df["dataset"] = ds
        frames.append(df)
        print(f"    {len(df)} file versions")

    inv = pd.concat(frames, ignore_index=True)
    inv["ym"] = inv["year"] + "-" + inv["month"]
    inv = inv.sort_values(["dataset", "ym", "version"])
    inv.to_csv(OUT / "inventory.csv", index=False)

    print("\n=== coverage by dataset")
    for ds, g in inv.groupby("dataset"):
        months = sorted(g["ym"].unique())
        cur = g[g["current"]]
        print(f"{ds}: {len(months)} months, {months[0]} to {months[-1]}; "
              f"{len(cur)} current versions; months with no current version: "
              f"{sorted(set(months) - set(cur['ym']))}")
        gaps = pd.period_range(months[0], months[-1], freq="M").strftime("%Y-%m")
        missing = [m for m in gaps if m not in set(months)]
        print(f"    calendar months missing: {len(missing)} "
              f"(first few: {missing[:6]}{' ...' if len(missing) > 6 else ''})")
        # First month after which coverage is continuously monthly
        s = set(months)
        start = months[-1]
        for m in reversed(list(gaps)):
            if m in s:
                start = m
            else:
                break
        print(f"    continuous monthly run starts: {start}")
        print(f"    max version seen: {g['version'].max()}")


if __name__ == "__main__":
    main()
