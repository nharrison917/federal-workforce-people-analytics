# -*- coding: utf-8 -*-
"""Tests for the seed mappings (sql/seeds/*.csv) loaded by 03_02."""

ALL_SEP_CODES = {"SA", "SB", "SC", "SD", "SE", "SG", "SH", "SJ", "SL"}
ALL_ACC_CODES = {"AA", "AB", "AC", "AD", "AE"}


def test_every_separation_code_mapped_once(con):
    rows = con.execute("SELECT separation_category_code FROM map_separation_category").fetchall()
    codes = [r[0] for r in rows]
    assert set(codes) == ALL_SEP_CODES
    assert len(codes) == len(set(codes))


def test_voluntary_is_quits_and_voluntary_retirement_only(con):
    """D5: voluntary = quits (SC) + voluntary retirements (SD)."""
    vol = {r[0] for r in con.execute(
        "SELECT separation_category_code FROM map_separation_category WHERE is_voluntary").fetchall()}
    assert vol == {"SC", "SD"}


def test_transfer_out_codes(con):
    tr = {r[0] for r in con.execute(
        "SELECT separation_category_code FROM map_separation_category WHERE is_transfer_out").fetchall()}
    assert tr == {"SA", "SB"}


def test_voluntary_and_transfer_are_disjoint(con):
    assert con.execute("SELECT count(*) FROM map_separation_category WHERE is_voluntary AND is_transfer_out").fetchone()[0] == 0


def test_every_accession_code_mapped_once(con):
    codes = [r[0] for r in con.execute("SELECT accession_category_code FROM map_accession_category").fetchall()]
    assert set(codes) == ALL_ACC_CODES
    assert len(codes) == len(set(codes))


def test_new_hire_vs_transfer_in(con):
    hires = {r[0] for r in con.execute(
        "SELECT accession_category_code FROM map_accession_category WHERE is_new_hire").fetchall()}
    assert hires == {"AC", "AD", "AE"}


def test_occ_cat_labels(q):
    assert q("occ_cat_label('P')") == "Professional"
    assert q("occ_cat_label('B')") == "Blue collar"
    assert q("occ_cat_label('*')") == "Unknown"
