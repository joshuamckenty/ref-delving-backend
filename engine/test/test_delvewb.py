import tempfile
from pathlib import Path

from engine.delvewb import ENGINE_VERSION, DelveWorkbook
from engine.literals import DELVING_METADATA_SHEET


def test_copy_defaults_to_writable(single_cell_a):
    wb = single_cell_a
    wb_copy = wb.copy()
    openpyxl_wb = wb_copy.wb
    assert openpyxl_wb.read_only is False


def test_compute_sheet_properties(single_cell_a):
    sheets = single_cell_a.compute_sheet_properties()
    columns = sheets[0]["columns"]
    assert len(columns) == 1
    column_A = columns["A"]
    assert column_A["width"] == 13
    assert column_A["header"] == "foo"  # This will change when we get better at headers


def test_headers(single_cell_a):
    headers = single_cell_a.headers("Sheet1")
    assert headers[0] == "foo"


def test_delving_metadata_not_in_sheet_properties(single_cell_a):
    delvewb = single_cell_a
    assert DELVING_METADATA_SHEET in delvewb.wb.sheetnames
    sheets = delvewb.compute_sheet_properties()
    for sheet in sheets:
        assert sheet["target"] != DELVING_METADATA_SHEET


def test_compute_sheet_properties_with_merged_cells(merge_cell_a_b1):
    delve_wb = merge_cell_a_b1
    sheets = delve_wb.compute_sheet_properties()
    columns = sheets[0]["columns"]
    assert len(columns) == 4
    column_A = columns["A"]
    assert column_A["width"] == 13


def test_delve_sheet_metadata(single_cell_a):
    delvewb = single_cell_a.copy(writeable=True)
    assert DELVING_METADATA_SHEET in delvewb.wb.sheetnames
    delvewb.set_metadata_row(type="foo", sub_type="bar", id="6", value="blatz")
    delvewb.set_metadata_row(type="checking_update", value="initial")
    delvewb.set_metadata_row(type="checking_update", value="updated")
    with tempfile.TemporaryDirectory() as tmpdirname:
        local_file_path = Path(tmpdirname) / "foo.xlsx"
        delvewb.save(local_file_path)
        updated_wb = DelveWorkbook(local_file_path)
        assert DELVING_METADATA_SHEET in updated_wb.wb.sheetnames
        assert updated_wb.wb.get_sheet_by_name(DELVING_METADATA_SHEET).sheet_state == 'hidden'
        metadata_row = updated_wb.get_metadata_row(type="foo", sub_type="bar", id="6")
        assert metadata_row["value"] == "blatz"
        updated_row = updated_wb.get_metadata_row(type="checking_update")
        assert updated_row["value"] == "updated"


def test_default_metadata(single_cell_a):
    delvewb = single_cell_a.copy(writeable=True)
    assert DELVING_METADATA_SHEET in delvewb.wb.sheetnames
    assert delvewb.get_metadata_timestamp() is not None
    assert delvewb.get_engine_version() == ENGINE_VERSION


def test_set_post_id(single_cell_a):
    delvewb = single_cell_a.copy(writeable=True)
    assert delvewb.get_post_id_metadata() is None
    delvewb.set_post_id_metadata("this is a long ID string")
    assert delvewb.get_post_id_metadata() == "this is a long ID string"

def test_engine_support_csv():
    delvewb = DelveWorkbook('./fixtures/csv/sample_csv.a.csv', writeable=True)
    assert delvewb.get_engine_version() == ENGINE_VERSION
    assert DELVING_METADATA_SHEET in delvewb.wb.sheetnames
    assert 'CSV' in delvewb.wb.sheetnames
    