"""Tests for the live tracker's recorded CSV, summed over a hover."""

import math
from pathlib import Path

import pytest

from heimdall_drone.drift.live_csv import live_sum, percent_difference, read_live

HEADER = "seq,ts,sent,dx,dy,ok\n"


def write(path: Path, rows: list[str]) -> Path:
    """Writes the live CSV's header and rows to path."""
    path.write_text(HEADER + "".join(row + "\n" for row in rows), encoding="utf-8")
    return path


def test_rows_inside_the_window_that_read_ok_are_summed(tmp_path):
    """ts is UTC milliseconds. Of five rows, one is before the window, one
    after, one not ok: two count."""
    path = write(
        tmp_path / "live.csv",
        [
            "1,1000,1,5.0,5.0,true",  # before the window
            "2,2000,1,1.5,-0.5,true",
            "3,2500,1,9.0,9.0,false",  # not ok: adds nothing
            "4,3000,1,2.0,-1.0,1",  # ok written as 1
            "5,4000,1,7.0,7.0,true",  # after the window
        ],
    )
    total = live_sum(read_live(path), 1.5, 3.5)
    assert (total.dx, total.dy, total.rows) == pytest.approx((3.5, -1.5, 2))


def test_a_row_with_no_numbers_because_it_was_not_ok_is_read(tmp_path):
    """The live tracker may leave dx and dy empty on a row it could not follow."""
    path = write(tmp_path / "live.csv", ["1,2000,1,,,false", "2,2100,1,1.0,2.0,0"])
    rows = read_live(path)
    assert len(rows) == 2
    assert live_sum(rows, 0, 10).rows == 0


def test_the_percent_difference_is_against_the_offline_slide():
    """Live 110 px against offline 100 px: +10%. Against 0: not a number."""
    assert percent_difference(110.0, 100.0) == pytest.approx(10.0)
    assert math.isnan(percent_difference(1.0, 0.0))


def test_an_old_six_column_file_is_read_with_ds_1(tmp_path):
    """Files from before ds have no ds column: rows read with ds 1.0."""
    rows = read_live(write(tmp_path / "live.csv", ["1,2000,1,1.5,-0.5,true"]))
    assert rows[0].ds == 1.0


def test_a_seven_column_file_gives_ds(tmp_path):
    """The new header carries ds."""
    path = tmp_path / "live.csv"
    path.write_text("seq,ts,sent,dx,dy,ok,ds\n1,2000,1,1.5,-0.5,true,1.0125\n", encoding="utf-8")
    assert read_live(path)[0].ds == 1.0125
