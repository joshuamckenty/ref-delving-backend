import datetime
from pathlib import Path

import openpyxl as xl
import pytest

from engine.clean_copy import CleanCopy
from engine.delvewb import DelveWorkbook


def test_flattens_formulas(clean_copy_a):
    clean_copy_a.flatten_formulas()
    assert clean_copy_a.wb["Sheet1"]["A1"].value == 35


def test_clean_copy_deletes_white_text(clean_copy_a):
    assert clean_copy_a.wb["Sheet1"]["B1"].value == 15
    clean_copy_a.remove_white_text()
    assert clean_copy_a.wb["Sheet1"]["B1"].value is None


def test_full_clean(clean_copy_a, tmp_path):
    assert clean_copy_a.wb["Hidden1"].sheet_state == "hidden"

    clean_copy_a.flatten_formulas()
    clean_copy_a.remove_hidden_sheets()
    clean_copy_a.remove_hidden_rows()
    clean_copy_a.remove_hidden_columns()
    clean_copy_a.remove_white_text()

    output_wb = tmp_path / "clean_copy_b.xlsx"
    clean_copy_a.save(output_wb)

    clean_copy_b = DelveWorkbook(output_wb)
    assert "Hidden1" not in clean_copy_b.wb
    assert clean_copy_b.wb["Sheet1"]["C1"].value == "D1"
    assert clean_copy_a.wb["Sheet1"]["A1"].value == 35


def test_remove_metadata(cleanup_anonymized_test_files, calculator_french: DelveWorkbook):
    clean_copy = CleanCopy(calculator_french.sheet_path, writeable=True)
    clean_copy.remove_metadata()
    props_dict = clean_copy.wb.properties.__dict__
    for prop in props_dict:
        if isinstance(props_dict[prop], str):
            assert props_dict[prop] == "" or props_dict[prop] is None
        elif isinstance(props_dict[prop], datetime.datetime):
            assert props_dict[prop] == datetime.datetime(1900, 1, 1)
        else:
            assert props_dict[prop] is None


@pytest.mark.skip("This test is failing because we can't import anonsheet right now")
def test_redact_wb(cleanup_anonymized_test_files, calculator_french_pii: DelveWorkbook):
    clean_copy = CleanCopy(calculator_french_pii.sheet_path, writeable=True)
    writeable_path = Path().cwd() / 'fixtures/clean_copy/calculator_french_pii.anonymized.xlsx'
    clean_copy.redact().save(writeable_path)
    test_wb = xl.load_workbook(writeable_path)
    test_sheet = test_wb['Sample PII']
    assert test_sheet['C28'].value.count('4242424242424242') == 0
    assert test_sheet['C13'].value.count('4242 4242 4242 4242') == 0
    assert test_sheet['C31'].value.count('800-555-1234') == 0
