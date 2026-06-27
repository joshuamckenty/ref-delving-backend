import csv
import functools
import operator
import re
from copy import copy
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

import humanize
import openpyxl as xl
from blake3 import blake3
from chardet.universaldetector import UniversalDetector
from longest_increasing_subsequence import longest_increasing_subsequence
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE, TYPE_FORMULA
from openpyxl.cell.read_only import EmptyCell
from openpyxl.utils.cell import (column_index_from_string,
                                 coordinate_from_string, get_column_letter)

from engine.literals import (MIME_TYPE_CSV, MIME_TYPE_XLSX,
                             SUPPORTED_FILE_EXTENSIONS)
from engine.translator import Translator


def hash_row(row):
    if not row:
        return None
    return blake3(
        "".join(
            [str(f"{index}-{prepare_cell_for_hashing(cell)}") for index, cell in enumerate(row)]
        ).encode("utf-8")
    ).hexdigest()


def prepare_cell_for_hashing(cell):
    if cell.data_type != TYPE_FORMULA:
        return cell.value
    if isinstance(cell, EmptyCell) or not cell.value:
        return cell.value
    if cell.value.startswith("="):
        return Translator(cell.value, cell.coordinate).to_r1c1()
    return cell.value


def adjacent_cells(coordinate_str, radius=1):
    (current_col, current_row) = coordinate_from_string(coordinate_str)
    col_idx = column_index_from_string(current_col)
    rows = [x for x in range(current_row - radius, current_row + radius + 1) if x > 0]
    cols = [get_column_letter(x) for x in range(col_idx - radius, col_idx + radius + 1) if x > 0]
    return [(col, row) for row in rows for col in cols if f"{col}{row}" != coordinate_str]


# Copy a sheet with style, format, layout, ect. from one Excel file to another Excel file
# Please add the ..path\\+\\file..  and  ..sheet_name.. according to your desire.
# more from: https://stackoverflow.com/a/69308502


def copy_sheet(source_sheet, target_sheet):
    copy_cells(source_sheet, target_sheet)  # copy all the cel values and styles
    copy_sheet_attributes(source_sheet, target_sheet)


def copy_sheet_attributes(source_sheet, target_sheet):
    if isinstance(source_sheet, xl.worksheet._read_only.ReadOnlyWorksheet):
        print("WARN: Shouldn't be copying sheets from a readonly source")
        return
    target_sheet.sheet_format = copy(source_sheet.sheet_format)
    target_sheet.sheet_properties = copy(source_sheet.sheet_properties)
    target_sheet.merged_cells = copy(source_sheet.merged_cells)
    target_sheet.page_margins = copy(source_sheet.page_margins)
    target_sheet.freeze_panes = copy(source_sheet.freeze_panes)

    # set row dimensions
    # So you cannot copy the row_dimensions attribute.
    # Does not work (because of meta data in the attribute I think).
    # So we copy every row's row_dimensions. That seems to work.
    for rn in range(len(source_sheet.row_dimensions)):
        target_sheet.row_dimensions[rn] = copy(source_sheet.row_dimensions[rn])

    if source_sheet.sheet_format.defaultColWidth is None:
        print("Unable to copy default column wide")
    else:
        target_sheet.sheet_format.defaultColWidth = copy(source_sheet.sheet_format.defaultColWidth)

    # set specific column width and hidden property
    # we cannot copy the entire column_dimensions attribute so we copy selected attributes
    for key, value in source_sheet.column_dimensions.items():
        # Excel actually groups multiple columns under 1 key. Use the min max attribute to also group the columns in the targetSheet
        target_sheet.column_dimensions[key].min = copy(source_sheet.column_dimensions[key].min)
        # https://stackoverflow.com/questions/36417278/openpyxl-can-not-read-consecutive-hidden-columns discussed the issue.
        # Note that this is also the case for the width, not onl;y the hidden property
        target_sheet.column_dimensions[key].max = copy(source_sheet.column_dimensions[key].max)
        target_sheet.column_dimensions[key].width = copy(
            source_sheet.column_dimensions[key].width
        )  # set width for every column
        target_sheet.column_dimensions[key].hidden = copy(
            source_sheet.column_dimensions[key].hidden
        )


def copy_cells(source_sheet, target_sheet):
    for r, row in enumerate(source_sheet.iter_rows()):
        for c, cell in enumerate(row):
            source_cell = cell
            if isinstance(source_cell, xl.cell.read_only.EmptyCell):
                continue
            copy_cell(source_cell, target_sheet, r, c)


def copy_cell(source_cell, target_sheet, r, c):
    target_cell = target_sheet.cell(column=(c + 1), row=(r + 1))
    target_cell._value = source_cell._value
    target_cell.data_type = source_cell.data_type

    if source_cell.has_style:
        target_cell.font = copy(source_cell.font)
        target_cell.border = copy(source_cell.border)
        target_cell.fill = copy(source_cell.fill)
        target_cell.number_format = copy(source_cell.number_format)
        target_cell.protection = copy(source_cell.protection)
        target_cell.alignment = copy(source_cell.alignment)

    if not isinstance(source_cell, xl.cell.ReadOnlyCell) and source_cell.hyperlink:
        target_cell._hyperlink = copy(source_cell.hyperlink)

    if not isinstance(source_cell, xl.cell.ReadOnlyCell) and source_cell.comment:
        target_cell.comment = copy(source_cell.comment)


def cell_is_empty(cell):
    if not cell:
        return True
    if isinstance(cell, EmptyCell):
        return True
    if cell.value is None:
        return True
    if cell.value == "":
        return True
    return False


def row_is_empty(row):
    if not row:
        return True
    return (
        False
        if next(
            (
                cell
                for cell in row
                if all([
                    cell,
                    not isinstance(cell, EmptyCell),
                    cell.value is not None,
                    cell.value != ""
                ])
            ),
            False,
        )
        else True
    )


def compute_collateral_moves(row_pairs):

    sorted_by_left_indices = sort_matched_rows(row_pairs, by="left")

    # get the second element of each set in the list
    right_indices_sorted_by_left = [idx[1] for idx in sorted_by_left_indices]

    # apply LIS
    collateral_right_indices = longest_increasing_subsequence(right_indices_sorted_by_left)
    moved_right_indices = [
        x for x in right_indices_sorted_by_left if x not in collateral_right_indices
    ]

    collateral = [row_pair for row_pair in row_pairs if row_pair[1] in collateral_right_indices]
    moves = [row_pair for row_pair in row_pairs if row_pair[1] in moved_right_indices]
    return moves, collateral


def sort_matched_rows(row_pairs, by: Literal["left", "right"] = None):
    if not by:
        raise ValueError("Please specify the side (left or right) to sort by")
    return sorted(row_pairs, key=operator.itemgetter(1 if by == "right" else 0))


def opxl_rows_cell_values_by_row(rows):
    return [[str(cell.value) if cell and cell.value else "" for cell in row] for row in rows]


def excel_alphabet_sort(a, b):
    if not a.isalpha() or not b.isalpha():
        raise ValueError(
            "excel_alphabet_sort error: only Excel column names (A, B, AA, AB, etc.) are supported."
        )
    if len(a) > 3 or len(b) > 3:
        raise ValueError(
            "excel_alphabet_sort error: Excel column names can only be 3 characters long."
        )

    if a == b:
        return 0
    if len(a) < len(b):
        return -1
    if len(a) > len(b):
        return 1
    if a < b:
        return -1
    return 1


def excel_col_row_sort(a, b, by_row=False):
    a_col, a_row = a
    b_col, b_row = b
    col_compare = excel_alphabet_sort(a_col, b_col)
    row_compare = -1 if a_row < b_row else 1 if a_row > b_row else 0

    if col_compare == 0:
        return row_compare
    if row_compare == 0:
        return col_compare

    if by_row:
        return row_compare if row_compare != 0 else col_compare
    return col_compare if col_compare != 0 else row_compare


def excel_alphabet_sort_arr(arr: List[str]):

    return sorted(arr, key=functools.cmp_to_key(excel_alphabet_sort))


def excel_alphabet_sort_keys(d: Dict[str, Any], from_target_scheme: bool = False, by_row=False):
    def sort_item(a, b):

        a_key, _ = a
        b_key, _ = b

        if from_target_scheme:
            _, a_col, a_row = parse_target_scheme(a_key)
            _, b_col, b_row = parse_target_scheme(b_key)
        else:
            a_col, a_row = coordinate_from_string(a_key)
            b_col, b_row = coordinate_from_string(b_key)

        if by_row:
            return excel_col_row_sort((a_col, a_row), (b_col, b_row), by_row)
        return excel_col_row_sort((a_col, a_row), (b_col, b_row))

    return dict(sorted(d.items(), key=functools.cmp_to_key(lambda a, b: sort_item(a, b))))


def excel_sort_row_keys(rows: List[List[Any]], from_target_scheme: bool = False):
    def sort_item(a, b):

        a_key, _ = a
        b_key, _ = b

        if from_target_scheme:
            _, _, a_row = parse_target_scheme(a_key)
            _, _, b_row = parse_target_scheme(b_key)
            return a_row - b_row
        return int(a_key) - int(b_key)

    return dict(sorted(rows.items(), key=functools.cmp_to_key(lambda a, b: sort_item(a, b))))


def parse_target_scheme(target_scheme: str):

    if not target_scheme:
        return None

    if "://" not in target_scheme:
        raise ValueError(
            f"Target scheme must be in the format [type]://[col?][row?], got {target_scheme}"
        )

    kind, coord = target_scheme.split("://")

    if coord.isalpha():
        return kind, coord, None
    if coord.isnumeric():
        return kind, None, int(coord)

    col, row = coordinate_from_string(coord)

    return kind, col, row


# TODO: No test coverage
def get_human_file_type(filename, actual_mime_type):

    filename = Path(filename)
    ext = filename.suffix.lower()

    human_readable_file_type = None
    mime_type_is_valid = True
    mime_type_matches = True

    expected_mime_type = guess_mime_type_from_filename(filename)
    mime_type_matches = expected_mime_type == actual_mime_type

    match ext:

        case ".xlsx":
            human_readable_file_type = "Microsoft Excel Workbook (.xlsx)"
        case ".xlsm":
            human_readable_file_type = "Microsoft Excel Macro-Enabled Workbook (.xlsm)"
        case ".xls":
            human_readable_file_type = "Microsoft Excel 97-2004 Workbook (.xls)"
        case ".xlsb":
            human_readable_file_type = "Microsoft Excel Binary Workbook (.xlsb)"
        case ".csv":
            human_readable_file_type = "Comma Separated Values (.csv)"
        case ".tsv":
            human_readable_file_type = "Tab Separated Values (.tsv)"
        case _:
            mime_type_is_valid = False
            human_readable_file_type = f"Unknown, invalid, or unsupported file type ({ext})"

    return human_readable_file_type, mime_type_is_valid, mime_type_matches


def guess_mime_type_from_filename(filename):

    # TODO: replace with mimetypes.guess_type built-in lib
    filename = Path(filename)
    ext = filename.suffix.lower()

    match ext:
        case ".xlsx":
            return MIME_TYPE_XLSX
        case ".xlsm":
            return "application/vnd.ms-excel.sheet.macroenabled.12"
        case ".xls":
            return "application/vnd.ms-excel"
        case ".xlsb":
            return "application/vnd.ms-excel.sheet.binary.macroenabled.12"
        case ".csv":
            return MIME_TYPE_CSV
        case ".tsv":
            return "text/tab-separated-values"
        case _:
            return None


def file_ext_for_mime_type(content_type):
    if not content_type:
        return None
    match content_type.lower():
        case "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":
            return ".xlsx"
        case "application/vnd.ms-excel.sheet.macroenabled.12":
            return ".xlsm"
        case "application/vnd.ms-excel":
            return ".xls"
        case "application/vnd.ms-excel.sheet.binary.macroenabled.12":
            return ".xlsb"
        case "text/csv":
            return ".csv"
        case "text/tab-separated-values":
            return ".tsv"
        case _:
            return None


def humanize_snake_to_sentence(snake_str):
    if not snake_str:
        return ''
    components = snake_str.split('_')
    if len(components) == 1:
        return snake_str.title()
    components[0] = components[0].title()
    return ' '.join(components)


def humanize_bool_to_str(value):
    if value is None:
        return None
    if value:
        return "Yes"
    else:
        return "No"


def humanize_value(value):
    if isinstance(value, bool):
        return humanize_bool_to_str(value)
    # elif isinstance(value, datetime.datetime):
        # return str(value)
    elif isinstance(value, int):
        return humanize.intcomma(value)
    elif isinstance(value, float):
        return humanize.intcomma(value)
    else:
        return value


def save_virtual_workbook(workbook: xl.Workbook, filename=None):
    suffix = Path(filename).suffix if filename else ".xlsx"
    with NamedTemporaryFile(suffix=suffix) as tf:
        workbook.save(tf.name)
        in_memory = BytesIO(tf.read())
        return in_memory.getvalue()


def copy_workbook(workbook: xl.Workbook, filename=None):
    suffix = Path(filename).suffix if filename else ".xlsx"
    with NamedTemporaryFile(suffix=suffix) as tf:
        workbook.save(tf.name)
        return xl.load_workbook(tf.name)


def load_workbook(input_file: Union[str, Path], **wb_options):

    # PRAGMA: Per opxl docs: https://openpyxl.readthedocs.io/en/stable/optimized.html?highlight=close#read-only-mode
    # when you load a workbook in read-only mode, you are responsible for closing the workbook yourself otherwise
    # it lives in memory until the process ends. —B

    input_file = Path(input_file)
    if not input_file.is_absolute():
        input_file = Path.cwd() / input_file

    if not input_file.exists():
        raise Exception(f"Error: file '{input_file}' does not exist.")

    if input_file.suffix not in SUPPORTED_FILE_EXTENSIONS:
        raise Exception(
            f"Error: file '{input_file}' is not a supported file type. Only {SUPPORTED_FILE_EXTENSIONS} files are supported.")

    wb: Optional[xl.Workbook] = None

    match input_file.suffix:

        case ".csv":
            wb = xl.Workbook()
            ws = wb.active
            ws.title = "CSV"
            encoding_result = detect_encoding(input_file)
            with open(input_file, 'r', encoding=encoding_result["encoding"]) as f:
                csv_reader = csv.reader((line.replace('\0', '') for line in f), delimiter=',')
                for row in csv_reader:
                    ws.append([ILLEGAL_CHARACTERS_RE.sub(' ', x) for x in row])
        case ".xlsx" | ".xlsm":
            wb = xl.load_workbook(input_file, **wb_options)

        case _:
            return None

    return wb


def detect_encoding(input_file):
    detector = UniversalDetector()
    with open(input_file, "rb") as rawfile:
        for line in rawfile.readlines():
            detector.feed(line)
            if detector.done:
                break
    detector.close()
    return detector.result


def ensure_valid_file_extension(filename: str, override_ext: str = None) -> str:

    proper_suffix = override_ext or Path(filename).suffix
    if not override_ext or not override_ext.startswith('.'):
        override_ext = '.xlsx'

    if proper_suffix not in SUPPORTED_FILE_EXTENSIONS:
        proper_suffix = override_ext

    full_path = Path(filename)
    suffixes = full_path.suffixes

    if not suffixes:
        return str(full_path.with_suffix(proper_suffix))

    for suffix in reversed(suffixes):
        if suffix in SUPPORTED_FILE_EXTENSIONS:
            full_path = full_path.with_suffix('')
        else:
            break

    return f"{full_path}{proper_suffix}"


def detect_mime_type_from_file_content(file_path: Union[str, Path]) -> Tuple[
        Optional[str],
        Optional[Literal['.xlsx', '.csv']]]:

    file_path = Path(file_path)
    if not file_path.is_absolute():
        file_path = Path.cwd() / file_path

    if not file_path.exists():
        raise FileNotFoundError(f"Error: file '{file_path}' does not exist.")

    try:
        with open(file_path, 'rb') as f:
            first_line = f.readline()

            # detect if file is csv:
            if first_line.startswith(b'\xEF\xBB\xBF'):
                return MIME_TYPE_CSV, ".csv"

            # detect if file is xlsx:
            elif first_line.startswith(b'\x50\x4B\x03\x04'):
                return MIME_TYPE_XLSX, ".xlsx"

            # don't want to try and figure out what it is
            else:
                return None, None
    except Exception as e:
        print(e)
        return None, None

    # read first 512 bytes of file and print it
    # try:
