from pathlib import Path

import pytest
from api.models.post import Post
from engine.delvewb import DelveWorkbook
from engine.wb_scanner import WorkbookScanner
from engine.utils import copy_workbook


def test_read_file_metadata(calculator_french: DelveWorkbook):
    wb = WorkbookScanner(calculator_french.sheet_path)
    props = wb.read_file_properties()
    assert props['metadata']['date_created'].year == 2002
    assert len(props['metadata']['author']) > 0
    assert props['metadata']['date_modified'].year == 2022
    assert len(props['metadata']['last_modified_by']) > 0
    assert props['metadata']['date_printed'].year == 2020
    assert props['metadata']['title'] == 'AOBook'


def test_wb_sheet_summaries(calculator_french: DelveWorkbook):
    wb = WorkbookScanner(calculator_french.sheet_path)
    sheets_summaries = wb.sheet_properties

    for sheet in sheets_summaries:
        assert sheet['title'] != '_delving'
        if sheet['title'] == 'List':
            assert sheet['hidden'] == True
        assert sheet['data_rows'] > 0


def test_wb_has_custom_metadata(calculator_french: DelveWorkbook):
    wb = WorkbookScanner(calculator_french.sheet_path)
    assert len(wb.custom_properties) > 0


@pytest.mark.skip(reason="This test is not working, we are not including all metadata in post uploads")
def test_wb_from_processed_post_has_custom_metadata(session, default_delving_user, calculator_french: DelveWorkbook):
    actual_path = Path(calculator_french.sheet_path).resolve()
    cp_path = (actual_path.parent / actual_path.stem).with_suffix('.test-copy.xlsx')
    wb = WorkbookScanner(actual_path)
    wb_copy = copy_workbook(wb.wb)
    wb_copy.save(str(cp_path))
    expected_props = wb.custom_properties
    with open(str(cp_path), 'rb') as f:
        Post.create_post_from_file(session, file_object=f, filename=Path(cp_path).name, user=default_delving_user)
    scan_copy = WorkbookScanner(cp_path)
    Path(cp_path).unlink(missing_ok=True)
    assert len(expected_props) > 0
    assert len(scan_copy.custom_properties) == len(expected_props)
