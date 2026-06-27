
from datetime import date, time
from typing import List, Union
from openpyxl.cell.read_only import EmptyCell, ReadOnlyCell
from openpyxl.workbook.workbook import Workbook
from openpyxl.cell.cell import TYPE_STRING, TYPE_FORMULA, TYPE_NUMERIC, TYPE_BOOL, TYPE_NULL, TYPE_INLINE, TYPE_ERROR
from openpyxl.utils.cell import column_index_from_string

from engine.cell_change import TYPE_DATE

# from openpyxl.cell.cell:

# TYPE_STRING = 's'
# TYPE_FORMULA = 'f'
# TYPE_NUMERIC = 'n'
# TYPE_BOOL = 'b'
# TYPE_NULL = 'n'
# TYPE_INLINE = 'inlineStr'
# TYPE_ERROR = 'e'
# TYPE_FORMULA_CACHE_STRING = 'str'

# VALID_TYPES = (TYPE_STRING, TYPE_FORMULA, TYPE_NUMERIC, TYPE_BOOL,
#                TYPE_NULL, TYPE_INLINE, TYPE_ERROR, TYPE_FORMULA_CACHE_STRING)

# _TYPES = {int: 'n', float: 'n', str: 's', bool: 'b'}


def mocked_opxl_row(list_of_values):
    return make_mocked_opxl_rows([list_of_values])[0]


def make_mocked_opxl_rows(
    rows: List[List],
    start_row: int = 1,
    row_indices: List[int] = None
) -> List[Union[ReadOnlyCell, EmptyCell]]:

    def _make_mocked_row(row, row_idx):
        # e.g., ReadOnlyCell(self, sheet, row, column, value, data_type='n', style_id=0)
        return [make_mocked_opxl_cell(col_idx, row_idx, value) for col_idx, value in enumerate(row, start=1)]

    if row_indices:
        return [_make_mocked_row(row, row_idx) for row, row_idx in zip(rows, row_indices)]
    else:
        return [_make_mocked_row(row, row_idx) for row_idx, row in enumerate(rows, start=start_row)]


def make_mocked_opxl_cell(
    col_letter_or_idx: str,
    row_number: int,
    value: Union[int, float, str, bool, None],
    data_type: Union[TYPE_STRING, TYPE_FORMULA, TYPE_NUMERIC, TYPE_BOOL, TYPE_NULL, TYPE_INLINE, TYPE_ERROR, TYPE_DATE] = None,
) -> Union[ReadOnlyCell, EmptyCell]:
    col_idx = col_letter_or_idx if isinstance(col_letter_or_idx, int) else column_index_from_string(col_letter_or_idx)
    cell = EmptyCell() if value == 'EmptyCell' else ReadOnlyCell('test', row_number, col_idx, value)
    if isinstance(value, int) and data_type == None:
        cell.data_type = TYPE_NUMERIC
    elif isinstance(value, float) and data_type == None:
        cell.data_type = TYPE_NUMERIC
    elif value is None and data_type == None:
        cell.data_type = TYPE_NULL
    elif isinstance(value, str) and data_type == None:
        if value and value.startswith('='):
            cell.data_type = TYPE_FORMULA
        else:
            cell.data_type = TYPE_STRING
    elif isinstance(value, bool) and data_type == None:
        cell.data_type = TYPE_BOOL
    elif isinstance(value, date) or isinstance(value, time):
        cell.data_type = TYPE_DATE
    else:
        cell.data_type = data_type

    return cell


def make_mocked_opxl_wb(
    rows: List[List]
) -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = 'test'
    for row in rows:
        ws.append(row)
    return wb
