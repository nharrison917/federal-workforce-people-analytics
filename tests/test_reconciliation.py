# -*- coding: utf-8 -*-
"""Tests for the flow reconciliation (sql/04_01_flow_reconciliation.sql).

Each test builds tiny synthetic emp/sep/acc tables in a fresh in-memory DuckDB,
runs the real 04_01 SQL, and checks the gaps against values known by
construction. Agency codes XX/YY/ZZ match no annotation in the seed file, so
the mechanism tests exercise the data-driven rules only.
"""
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]
SQL = (ROOT / "sql" / "04_01_flow_reconciliation.sql").read_text(encoding="utf-8")

JAN, FEB, MAR, APR = "2020-01-01", "2020-02-01", "2020-03-01", "2020-04-01"


@pytest.fixture
def run(con):  # con (from conftest) only ensures cwd = project root
    """Build synthetic tables, run 04_01, return a fresh connection.

    emp:  [(agency, month, n, schedule)]
    sep:  [(agency, event_month, file_month, n, sep_group, is_transfer_out, is_drp, schedule)]
    acc:  [(agency, event_month, file_month, n, is_new_hire, schedule)]
    """
    def _run(emp, sep=(), acc=()):
        c = duckdb.connect()

        def make(name, cols, types, rows):
            c.execute(f"CREATE TABLE {name}_spec ({', '.join(f'{a} {t}' for a, t in zip(cols, types))}, n INTEGER)")
            for r in rows:
                c.execute(f"INSERT INTO {name}_spec VALUES ({', '.join('?' * (len(cols) + 1))})", list(r))
            c.execute(f"CREATE TABLE {name} AS SELECT {', '.join(cols)} FROM (SELECT *, unnest(range(n)) FROM {name}_spec)")

        make("emp", ["agency_code", "month", "schedule_group"], ["VARCHAR", "DATE", "VARCHAR"],
             [(a, m, s, n) for a, m, n, s in emp])
        make("sep", ["agency_code", "event_month", "file_month", "sep_group", "is_transfer_out", "is_drp", "schedule_group"],
             ["VARCHAR", "DATE", "DATE", "VARCHAR", "BOOLEAN", "BOOLEAN", "VARCHAR"],
             [(a, e, f, g, t, d, s, n) for a, e, f, n, g, t, d, s in sep])
        make("acc", ["agency_code", "event_month", "file_month", "is_new_hire", "schedule_group"],
             ["VARCHAR", "DATE", "DATE", "BOOLEAN", "VARCHAR"],
             [(a, e, f, h, s, n) for a, e, f, n, h, s in acc])
        c.execute(SQL)
        return c
    return _run


def agency_row(c, agency, month, cols="gap, gap_file, gap_lag"):
    return c.execute(f"SELECT {cols} FROM rec_flow_agency WHERE agency_code = ? AND month = ?",
                     [agency, month]).fetchone()


def govt(c, month, col="gap"):
    return c.execute(f"SELECT {col} FROM rec_flow_govt WHERE month = ?", [month]).fetchone()[0]


FT = "Full-time"


def test_flows_that_balance_give_zero_gap(run):
    c = run(emp=[("XX", JAN, 100, FT), ("XX", FEB, 102, FT)],
            sep=[("XX", FEB, FEB, 3, "Quit", False, False, FT)],
            acc=[("XX", FEB, FEB, 5, True, FT)])
    assert agency_row(c, "XX", FEB) == (0, 0, 0)


def test_first_month_has_no_gap(run):
    c = run(emp=[("XX", JAN, 100, FT), ("XX", FEB, 100, FT)])
    assert agency_row(c, "XX", JAN, "hc_prev, gap") == (None, None)


def test_unrecorded_exit_is_a_negative_gap(run):
    c = run(emp=[("XX", JAN, 100, FT), ("XX", FEB, 99, FT)])
    assert agency_row(c, "XX", FEB, "gap")[0] == -1


def test_transfer_recorded_on_both_sides_cancels(run):
    c = run(emp=[("XX", JAN, 10, FT), ("YY", JAN, 10, FT), ("XX", FEB, 9, FT), ("YY", FEB, 11, FT)],
            sep=[("XX", FEB, FEB, 1, "Transfer out", True, False, FT)],
            acc=[("YY", FEB, FEB, 1, False, FT)])
    assert agency_row(c, "XX", FEB, "gap")[0] == 0
    assert agency_row(c, "YY", FEB, "gap")[0] == 0
    assert govt(c, FEB) == 0
    assert govt(c, FEB, "sep_transfer_out") == 1 and govt(c, FEB, "acc_transfer_in") == 1


def test_transfer_recorded_only_by_receiver(run):
    """The Army -> DoD 2022 pattern: accession at the receiver, no separation at the sender."""
    c = run(emp=[("XX", JAN, 10, FT), ("YY", JAN, 10, FT), ("XX", FEB, 9, FT), ("YY", FEB, 11, FT)],
            acc=[("YY", FEB, FEB, 1, False, FT)])
    assert agency_row(c, "XX", FEB, "gap")[0] == -1
    assert agency_row(c, "YY", FEB, "gap")[0] == 0
    assert govt(c, FEB) == -1


def test_agency_gaps_sum_to_government_gap(run):
    c = run(emp=[("XX", JAN, 50, FT), ("YY", JAN, 30, FT), ("XX", FEB, 47, FT), ("YY", FEB, 35, FT),
                 ("ZZ", FEB, 4, FT)],
            sep=[("XX", FEB, FEB, 2, "Quit", False, False, FT)],
            acc=[("YY", FEB, FEB, 3, True, FT)])
    total = c.execute("SELECT sum(gap) FROM rec_flow_agency WHERE month = ?", [FEB]).fetchone()[0]
    assert total == govt(c, FEB) == (86 - 80) - (3 - 2)


def test_month_end_retirement_shows_as_paired_gaps_and_lag_model_removes_them(run):
    """Retirement effective on the last day of Feb: still in the Feb snapshot, gone in Mar."""
    c = run(emp=[("XX", JAN, 100, FT), ("XX", FEB, 100, FT), ("XX", MAR, 99, FT)],
            sep=[("XX", FEB, FEB, 1, "Retirement - voluntary", False, False, FT)])
    assert agency_row(c, "XX", FEB) == (1, 1, 0)
    assert agency_row(c, "XX", MAR) == (-1, -1, 0)


def test_lag_model_applies_to_drp_quits_but_not_ordinary_quits(run):
    c = run(emp=[("XX", JAN, 100, FT), ("XX", FEB, 100, FT), ("XX", MAR, 98, FT)],
            sep=[("XX", FEB, FEB, 1, "Quit", False, True, FT),     # DRP quit at month end
                 ("XX", MAR, MAR, 1, "Quit", False, False, FT)])   # ordinary quit, same month
    assert agency_row(c, "XX", FEB, "gap, gap_lag") == (1, 0)
    # Mar: the DRP leaver drops out of the snapshot (effective basis -1);
    # the ordinary quit is matched in its own month on both bases.
    assert agency_row(c, "XX", MAR, "gap, gap_lag") == (-1, 0)


def test_late_reported_separation_differs_by_basis(run):
    """Effective Feb, processed in the Mar file: correct on the effective basis only."""
    c = run(emp=[("XX", JAN, 100, FT), ("XX", FEB, 99, FT), ("XX", MAR, 99, FT)],
            sep=[("XX", FEB, MAR, 1, "Quit", False, False, FT)])
    assert agency_row(c, "XX", FEB, "gap, gap_file") == (0, -1)
    assert agency_row(c, "XX", MAR, "gap, gap_file") == (0, 1)


def test_missing_month_is_flagged_and_counted_as_zero(run):
    c = run(emp=[("XX", JAN, 10, FT), ("XX", MAR, 10, FT), ("YY", JAN, 5, FT), ("YY", FEB, 5, FT), ("YY", MAR, 5, FT)])
    assert agency_row(c, "XX", FEB, "hc, hc_missing, gap") == (0, True, -10)
    assert agency_row(c, "XX", MAR, "hc_missing, gap") == (False, 10)
    assert agency_row(c, "XX", JAN, "hc_missing")[0] is False


def test_agency_before_first_appearance_is_not_missing(run):
    c = run(emp=[("XX", JAN, 10, FT), ("XX", FEB, 10, FT), ("YY", FEB, 5, FT)],
            acc=[("YY", FEB, FEB, 5, True, FT)])
    assert agency_row(c, "YY", JAN, "hc, hc_missing")[0:2] == (0, False)
    assert agency_row(c, "YY", FEB, "gap")[0] == 0


def test_seasonal_non_pay_status_isolated_by_gap_seasonal(run):
    c = run(emp=[("XX", JAN, 90, FT), ("XX", JAN, 10, "Seasonal"),
                 ("XX", FEB, 90, FT), ("XX", FEB, 4, "Seasonal")])
    assert agency_row(c, "XX", FEB, "gap, gap_seasonal") == (-6, -6)


# --- mechanism classification (rec_gap_flags): |gap| > 100 and > 1% of headcount

def mechanism(c, agency, month):
    r = c.execute("SELECT mechanism FROM rec_gap_flags WHERE agency_code = ? AND month = ?",
                  [agency, month]).fetchone()
    return r[0] if r else None


def test_small_gaps_are_not_flagged(run):
    c = run(emp=[("XX", JAN, 20000, FT), ("XX", FEB, 19850, FT)])  # 150 < 1% of 20,000
    assert mechanism(c, "XX", FEB) is None


def test_mechanism_month_end(run):
    c = run(emp=[("XX", JAN, 5000, FT), ("XX", FEB, 5000, FT), ("XX", MAR, 4800, FT)],
            sep=[("XX", FEB, FEB, 200, "Retirement - voluntary", False, False, FT)])
    assert mechanism(c, "XX", FEB) == "Month-end effective dates"
    assert mechanism(c, "XX", MAR) == "Month-end effective dates"


def test_mechanism_seasonal(run):
    c = run(emp=[("XX", JAN, 4000, FT), ("XX", JAN, 1000, "Seasonal"),
                 ("XX", FEB, 4000, FT), ("XX", FEB, 700, "Seasonal"),
                 ("XX", MAR, 4000, FT), ("XX", MAR, 690, "Seasonal")])
    assert mechanism(c, "XX", FEB) == "Seasonal non-pay status"


def test_mechanism_reversal(run):
    c = run(emp=[("XX", JAN, 5000, FT), ("XX", FEB, 4700, FT), ("XX", MAR, 5000, FT)])
    assert mechanism(c, "XX", FEB) == "Reverses within one month"
    assert mechanism(c, "XX", MAR) == "Reverses within one month"


def test_mechanism_missing_submission_takes_priority(run):
    # YY keeps Feb in the calendar (rec_calendar = months present in emp).
    c = run(emp=[("XX", JAN, 5000, FT), ("XX", MAR, 5000, FT), ("XX", APR, 5000, FT),
                 ("YY", JAN, 10, FT), ("YY", FEB, 10, FT), ("YY", MAR, 10, FT), ("YY", APR, 10, FT)])
    assert mechanism(c, "XX", FEB) == "Missing submission"
    assert mechanism(c, "XX", MAR) == "Missing submission"


def test_mechanism_unexplained(run):
    c = run(emp=[("XX", JAN, 5000, FT), ("XX", FEB, 4700, FT), ("XX", MAR, 4700, FT)])
    assert mechanism(c, "XX", FEB) == "Unexplained"
