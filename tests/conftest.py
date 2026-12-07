# -*- coding: utf-8 -*-
"""Shared fixtures: an in-memory DuckDB with only the Stage 03 band/mapping rules.

Loading sql/03_02_bands_and_mappings.sql alone (no raw data) means these tests
run in well under a second and exercise the exact SQL the warehouse uses.
"""
import os
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def con():
    os.chdir(ROOT)  # seed CSV paths in the SQL are relative to the project root
    c = duckdb.connect()
    c.execute((ROOT / "sql" / "03_02_bands_and_mappings.sql").read_text(encoding="utf-8"))
    yield c
    c.close()


@pytest.fixture
def q(con):
    """Evaluate a scalar SQL expression."""
    return lambda expr: con.execute(f"SELECT {expr}").fetchone()[0]
