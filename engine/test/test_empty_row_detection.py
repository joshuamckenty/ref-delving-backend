# Empty Row Detection
# 1) We want to ignore trailing whitespace in sheets.
# 2) We want to not create fancy hashes for empty rows

from openpyxl.cell.read_only import EmptyCell, ReadOnlyCell

from engine.literals import EMPTY_ROW_HASH_PREFIX
from engine.test.make_mocked_opxl import make_mocked_opxl_rows
from engine.utils import cell_is_empty, row_is_empty


def test_empty_cell_detection():
    row = [EmptyCell(), ReadOnlyCell('test', 1, 1, ''), ReadOnlyCell('test', 1, 2, None)]
    for cell in row:
        assert cell_is_empty(cell)


def test_empty_row_detection():
    assert all(row_is_empty(row) for row in make_mocked_opxl_rows([['', '', '']]))
    assert all(row_is_empty(row) for row in make_mocked_opxl_rows([[None, None, None]]))
    assert row_is_empty([EmptyCell(), ReadOnlyCell('test', 1, 1, ''), ReadOnlyCell('test', 1, 2, None)])
    assert not all(row_is_empty(row) for row in make_mocked_opxl_rows([['apples', '', None]]))
    assert not all(row_is_empty(row) for row in make_mocked_opxl_rows([['apples', 'bananas', 'cherries']]))
    assert not all(row_is_empty(row) for row in make_mocked_opxl_rows([[None, None, 'cherries']]))


def test_empty_rows_in_the_sheet_have_simple_hash(captable_ownership_v1):
    hashes = captable_ownership_v1.hashes("Ownership")
    assert hashes[3] == f"{EMPTY_ROW_HASH_PREFIX}_1"
    assert hashes[14] == f"{EMPTY_ROW_HASH_PREFIX}_2"
    assert hashes[16] == f"{EMPTY_ROW_HASH_PREFIX}_3"


def test_empty_rows_in_the_sheet_have_no_min_hash(captable_ownership_v1):
    hashes = captable_ownership_v1.hashes("Ownership")  # calling hashes computes the min_hashes as well.
    min_hashes = captable_ownership_v1._min_hashes["Ownership"]
    assert min_hashes[15] is not None
    assert 3 not in min_hashes.keys()
    assert 14 not in min_hashes.keys()
    assert 16 not in min_hashes.keys()


def test_trailing_empty_rows_are_ignored(trailing_whitespace):
    assert trailing_whitespace.wb["Sheet1"].max_row > 1
    hashes = trailing_whitespace.hashes("Sheet1")
    assert len(hashes) == 1
    assert 2 not in hashes.keys()
    # NB: This test may stop working when we detect formatting changes.


def test_max_rows_method(trailing_whitespace):
    assert trailing_whitespace.max_row("Sheet1") == 1


def test_dont_test_ingest_performance():
    # just kidding we have no performance tests. :-(
    pass
