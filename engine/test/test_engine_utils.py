import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from test.test_helper_utils import (make_dict_of_cells, make_dict_of_rows,
                                    order_of_dict_keys_match)

import pytest

from engine.literals import MIME_TYPE_CSV, MIME_TYPE_XLSX
from engine.utils import (copy_workbook, detect_mime_type_from_file_content,
                          ensure_valid_file_extension, excel_alphabet_sort_arr,
                          excel_alphabet_sort_keys, excel_sort_row_keys,
                          parse_target_scheme, row_is_empty)


def test_row_is_empty(add_row_a_b5):

    empty_rows = []

    for idx, row in enumerate(add_row_a_b5.wb["Sheet1"].iter_rows()):
        if row_is_empty(row):
            empty_rows.append(idx + 1)  # we a 1-based index

    assert empty_rows == [7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26]


def test_parse_target_scheme():
    assert parse_target_scheme("cell://A1") == ("cell", "A", 1)
    assert parse_target_scheme("cell://AA1") == ("cell", "AA", 1)
    assert parse_target_scheme("cell://AA11") == ("cell", "AA", 11)
    assert parse_target_scheme("cell://AB110") == ("cell", "AB", 110)
    assert parse_target_scheme("row://1") == ("row", None, 1)
    assert parse_target_scheme("row://11") == ("row", None, 11)
    assert parse_target_scheme("row://110") == ("row", None, 110)
    assert parse_target_scheme("col://A") == ("col", "A", None)
    assert parse_target_scheme("col://AA") == ("col", "AA", None)
    assert parse_target_scheme("col://AB") == ("col", "AB", None)


def test_excel_alphabet_sort_arr():
    assert excel_alphabet_sort_arr(["A", "B", "C"]) == ["A", "B", "C"]
    assert excel_alphabet_sort_arr(["C", "B", "A"]) == ["A", "B", "C"]
    assert excel_alphabet_sort_arr(["A", "C", "B"]) == ["A", "B", "C"]
    assert excel_alphabet_sort_arr(["B", "A", "C"]) == ["A", "B", "C"]
    assert excel_alphabet_sort_arr(["B", "C", "A"]) == ["A", "B", "C"]
    assert excel_alphabet_sort_arr(["C", "A", "B"]) == ["A", "B", "C"]
    assert excel_alphabet_sort_arr(
        ["A", "AA", "AAA", "BBA", "AAB", "AAC", "AB", "AC", "B", "C", "ZZ", "ZZZ", "AZZ"]
    ) == ["A", "B", "C", "AA", "AB", "AC", "ZZ", "AAA", "AAB", "AAC", "AZZ", "BBA", "ZZZ"]


def test_excel_alphabet_sort_keys():

    assert excel_alphabet_sort_keys({"C3": 3, "B2": 2, "A1": 1}) == {"A1": 1, "B2": 2, "C3": 3}
    assert excel_alphabet_sort_keys({"A1": 1, "B2": 2, "C3": 3}) == {"A1": 1, "B2": 2, "C3": 3}
    assert excel_alphabet_sort_keys({"C3": 3, "A1": 1, "B2": 2}) == {"A1": 1, "B2": 2, "C3": 3}

    orig = excel_alphabet_sort_keys(
        {
            "A1": 1,
            "AA4": 4,
            "AAA8": 8,
            "A110": 110,
            "BBA11": 11,
            "AAB9": 9,
            "AAC10": 10,
            "AB5": 5,
            "AC6": 6,
            "B2": 2,
            "C3": 3,
            "ZZ7": 7,
            "ZZZ13": 13,
            "AZZ12": 12,
        }
    )

    expected = {
        "A1": 1,
        "A110": 110,
        "B2": 2,
        "C3": 3,
        "AA4": 4,
        "AB5": 5,
        "AC6": 6,
        "ZZ7": 7,
        "AAA8": 8,
        "AAB9": 9,
        "AAC10": 10,
        "AZZ12": 12,
        "BBA11": 11,
        "ZZZ13": 13,
    }

    assert order_of_dict_keys_match(orig, expected)

    orig = excel_alphabet_sort_keys(
        {
            "A1": 1,
            "AA4": 4,
            "AAA8": 8,
            "A110": 110,
            "BBA11": 11,
            "AAB9": 9,
            "AAC10": 10,
            "AB5": 5,
            "AC6": 6,
            "B2": 2,
            "C3": 3,
            "ZZ7": 7,
            "ZZZ13": 13,
            "AZZ12": 12,
        },
        by_row=True,
    )

    expected = {
        "A1": 1,
        "B2": 2,
        "C3": 3,
        "AA4": 4,
        "AB5": 5,
        "AC6": 6,
        "ZZ7": 7,
        "AAA8": 8,
        "AAB9": 9,
        "AAC10": 10,
        "BBA11": 11,
        "AZZ12": 12,
        "ZZZ13": 13,
        "A110": 110,
    }

    assert order_of_dict_keys_match(orig, expected)

    orig = excel_alphabet_sort_keys(
        {
            "cell://A1": 1,
            "cell://AA4": 4,
            "cell://AAA8": 8,
            "cell://A110": 110,
            "cell://BBA11": 11,
            "cell://AAB9": 9,
            "cell://AAC10": 10,
            "cell://AB5": 5,
            "cell://AC6": 6,
            "cell://B2": 2,
            "cell://C3": 3,
            "cell://ZZ7": 7,
            "cell://ZZZ13": 13,
            "cell://AZZ12": 12,
        },
        from_target_scheme=True,
    )

    expected = {
        "cell://A1": 1,
        "cell://A110": 110,
        "cell://B2": 2,
        "cell://C3": 3,
        "cell://AA4": 4,
        "cell://AB5": 5,
        "cell://AC6": 6,
        "cell://ZZ7": 7,
        "cell://AAA8": 8,
        "cell://AAB9": 9,
        "cell://AAC10": 10,
        "cell://AZZ12": 12,
        "cell://BBA11": 11,
        "cell://ZZZ13": 13,
    }

    assert order_of_dict_keys_match(orig, expected)

    orig = excel_alphabet_sort_keys(
        make_dict_of_cells(
            [
                24,
                26,
                30,
                32,
                35,
                36,
                37,
                50,
                53,
                54,
                74,
                76,
                10,
                11,
                15,
                81,
                115,
                123,
                114,
                118,
                119,
                120,
            ],
            ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K"],
            randomize_order=True,
        ),
        from_target_scheme=True,
        by_row=True,
    )

    expected = make_dict_of_cells(
        [
            10,
            11,
            15,
            24,
            26,
            30,
            32,
            35,
            36,
            37,
            50,
            53,
            54,
            74,
            76,
            81,
            114,
            115,
            118,
            119,
            120,
            123,
        ],
        ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K"],
        by_row=True,
    )

    assert order_of_dict_keys_match(orig, expected)


def test_excel_sort_row_keys():

    orig = excel_sort_row_keys(
        {
            "row://10": 10,
            "row://4": 4,
            "row://8": 8,
            "row://1": 1,
            "row://100": 100,
        },
        from_target_scheme=True,
    )
    expected = {
        "row://1": 1,
        "row://4": 4,
        "row://8": 8,
        "row://10": 10,
        "row://100": 100,
    }

    assert order_of_dict_keys_match(orig, expected)

    orig = excel_sort_row_keys(
        {
            "10": 10,
            "4": 4,
            "8": 8,
            "1": 1,
            "100": 100,
        }
    )

    expected = {
        "1": 1,
        "4": 4,
        "8": 8,
        "10": 10,
        "100": 100,
    }

    assert order_of_dict_keys_match(orig, expected)

    orig = excel_sort_row_keys(
        make_dict_of_rows(
            [
                24,
                26,
                30,
                32,
                35,
                36,
                37,
                50,
                53,
                54,
                74,
                76,
                10,
                11,
                15,
                81,
                115,
                123,
                114,
                118,
                119,
                120,
            ],
            randomize_order=True,
        ),
        from_target_scheme=True,
    )

    expected = make_dict_of_rows(
        [
            10,
            11,
            15,
            24,
            26,
            30,
            32,
            35,
            36,
            37,
            50,
            53,
            54,
            74,
            76,
            81,
            114,
            115,
            118,
            119,
            120,
            123,
        ],
    )

    assert order_of_dict_keys_match(orig, expected)


def test_copy_workbook():

    import openpyxl as xl

    wb = xl.Workbook()
    ws = wb.active
    ws["A1"] = "Hello"
    ws["A2"] = "World"
    ws["A3"] = "!"
    ws["A4"] = "Hello"
    ws["A5"] = "World"
    ws["A6"] = "!"

    with TemporaryDirectory() as tmpdir:
        wb.save(Path(tmpdir) / "test.xlsx")

        wb2 = copy_workbook(wb)

        assert wb2 is not wb
        assert wb2.active is not wb.active
        assert wb2.active["A1"].value == "Hello"
        assert wb2.active["A2"].value == "World"
        assert wb2.active["A3"].value == "!"
        assert wb2.active["A4"].value == "Hello"
        assert wb2.active["A5"].value == "World"
        assert wb2.active["A6"].value == "!"


@pytest.mark.parametrize(
    "filename, ext, expected",
    [
        ("filename", None, "filename.xlsx"),
        ("filename.xlsx", None, "filename.xlsx"),
        ("filename.xlsx.xlsx", None, "filename.xlsx"),
        ("filename.csv", None, "filename.csv"),
        ("filename", ".csv", "filename.csv"),
        ("filename.csv", ".xlsx", "filename.xlsx"),
        ("filename.xlsm", None, "filename.xlsm"),
        ("filename.xlsx", ".csv", "filename.csv"),
        ("filename.a.b.c", ".csv", "filename.a.b.c.csv"),
        ("filename.a.b.c.xlsx", ".xlsx", "filename.a.b.c.xlsx"),
        ("filename.a", None, "filename.a.xlsx"),
        ("/path/to/filename", None, "/path/to/filename.xlsx"),
        ("/path/to/filename.a.xlsx", None, "/path/to/filename.a.xlsx"),
    ],
)
def test_ensure_valid_file_extension(filename, ext, expected):
    assert ensure_valid_file_extension(filename, ext) == expected


@pytest.mark.parametrize(
    "filename, corrected_ext, expected_mime_type",
    [
        ("actually_xlsx", ".xlsx", MIME_TYPE_XLSX),
        ("actually_xlsx.xlsx", ".xlsx", MIME_TYPE_XLSX),
        ("actually_xlsx.csv", ".xlsx", MIME_TYPE_XLSX),
        ("actually_csv", ".csv", MIME_TYPE_CSV),
        ("actually_csv.csv", ".csv", MIME_TYPE_CSV),
        ("actually_csv.xlsx", ".csv", MIME_TYPE_CSV),
        ("actually_bogus", None, None),
        ("actually_bogus.csv", None, None),
        ("actually_bogus.xlsx", None, None),
        ("actually_empty", None, None),
        ("actually_empty.csv", None, None),
        ("actually_empty.xlsx", None, None),
    ],
)
def test_detect_mime_type_from_file_content(filename, corrected_ext, expected_mime_type, sample_csv_a, single_cell_a):

    with TemporaryDirectory() as tmpdir:

        file = filename.split(".")[0]
        actually = file.split("_")[1]
        dst = Path(tmpdir) / filename

        match actually:

            case "xlsx":
                shutil.copy(single_cell_a.sheet_path, dst)

            case "csv":
                shutil.copy(sample_csv_a.sheet_path, dst)

            case "bogus":
                with dst.open("wb") as f:
                    f.write(os.urandom(128))

            case "empty":
                dst.touch()

            case _:
                pass

        assert detect_mime_type_from_file_content(dst) == (expected_mime_type, corrected_ext)
