import math
from datetime import datetime
from enum import Enum
from typing import List, Optional
from urllib.parse import quote, unquote

from openpyxl.cell import Cell
from openpyxl.cell.cell import (TYPE_BOOL, TYPE_FORMULA, TYPE_NUMERIC,
                                TYPE_STRING)
from openpyxl.cell.read_only import EmptyCell

SMALLEST_NON_SCINOTE = 1e-4
BIGGEST_NON_SCINOTE = 1e16
TYPE_DATE = 'd'
FLOATING_POINT_TOLERANCE = 0.000000000000001  # 1E-15
EXCEL_VISIBLE_FIELD_LENGTH = 16


class CELL_TYPE(Enum):
    FORMULA = 'formula'
    DATA = 'data'


class CELL_CHANGE_TYPE(Enum):
    CHANGED = "changed"
    ADDED = "added"
    DELETED = "deleted"
    MUTATED = "mutated"


def is_different(right_cell: Cell, left_cell: Cell):
    if not right_cell and not left_cell:
        return False
    right_value = right_cell and right_cell.value or None
    left_value = left_cell and left_cell.value or None
    if not right_value and not left_value:
        return False
    if all([right_cell and right_cell.data_type == TYPE_NUMERIC,
            left_cell and left_cell.data_type == TYPE_NUMERIC]):
        if not right_value or not left_value:
            return True
        return float_is_different(right_value, left_value)
    return right_value != left_value


def sci_parts(sci_string):
    parts = sci_string.split("e")
    if len(parts) > 1:
        return (parts[0], float(parts[1]))
    return (parts[0], 1.0)


def float_is_different(before, after, tolerance=FLOATING_POINT_TOLERANCE):
    before_str = f"{before}"
    after_str = f"{after}"
    if "e" in before_str or "e" in after_str:
        (before_mantissa, before_exponent) = sci_parts(before_str)
        (after_mantissa, after_exponent) = sci_parts(after_str)
        if before_exponent == after_exponent:
            return float_is_different(float(before_mantissa), float(after_mantissa))
    shortest_number = min(len(before_str), len(after_str))
    if shortest_number >= EXCEL_VISIBLE_FIELD_LENGTH:
        compare_length = shortest_number - 1
        return before_str[:compare_length] != after_str[:compare_length]
    return not math.isclose(
        before or 0.0,
        after or 0.0,
        rel_tol=tolerance,
        abs_tol=tolerance)


def is_formula(value):
    return value and isinstance(value, str) and len(value) > 0 and value[0] == '='


def unquote_not_none(value):
    if value is not None:
        if isinstance(value, float):
            return unquote(f"{value}")
        return unquote(f"{value}")
    else:
        return None


def quote_not_none(value):
    if isinstance(value, datetime):
        return quote(f"{value.isoformat()}")
    if value is not None:
        if isinstance(value, float):
            return quote(f"{value}")
        return quote(f"{value}")
    else:
        return None


def typed_quoted_value(type, value):
    try:
        if type == TYPE_NUMERIC:
            return value and float(value) or None
        elif type == TYPE_BOOL:
            return bool(value == "TRUE" or value == "True")
        elif type in [TYPE_FORMULA, TYPE_STRING]:
            return unquote_not_none(value)
        elif type == TYPE_DATE:
            return value and datetime.fromisoformat(unquote_not_none(value)) or None
    except Exception as e:
        print("Type coercion failed...", e)
    return unquote_not_none(value)


class CellChange:
    old_cell: Cell
    new_cell: Cell
    old_value: str
    new_value: str
    old_data_type: str
    new_data_type: str
    cell_type: CELL_TYPE
    old_cell_type: CELL_TYPE
    coord: str
    labels: List[str]
    key: str
    old_row: str
    impacted_by: Optional[List[str]] = None

    def __init__(self, right_wb, coord, old_cell: Cell, new_cell: Cell, impacted_by=None):
        self.old_cell = old_cell
        self.new_cell = new_cell
        self.old_value = old_cell and old_cell.value or None
        self.new_value = new_cell and new_cell.value or None
        self.old_data_type = old_cell and old_cell.data_type or None
        self.new_data_type = new_cell and new_cell.data_type or None
        self.coord = coord
        self.impacted_by = impacted_by

        self.labels = right_wb and right_wb.label_of_cell(old_cell, coord)
        self.key = right_wb and right_wb.key_of_cell(old_cell, coord)
        self.old_row = None
        if old_cell and not isinstance(old_cell, EmptyCell):
            self.old_row = old_cell.row

        self.old_cell_type = is_formula(self.old_value) and CELL_TYPE.FORMULA or CELL_TYPE.DATA
        if self.new_value:
            self.cell_type = is_formula(self.new_value) and CELL_TYPE.FORMULA or CELL_TYPE.DATA
        else:
            self.cell_type = self.old_cell_type

    @classmethod
    def from_dict(cls, change_dict):
        old_data_type = change_dict.get("old_data_type", None)
        new_data_type = change_dict.get("new_data_type", None)
        old_value = typed_quoted_value(old_data_type, change_dict.get("old_value"))
        new_value = typed_quoted_value(new_data_type, change_dict.get("new_value"))
        old_cell_type = old_value and CELL_TYPE(change_dict["old_cell_type"]) or CELL_TYPE.DATA
        cell_type = new_value and CELL_TYPE(change_dict["cell_type"]) or old_cell_type
        coord = change_dict["target"][7:]
        labels = change_dict["labels"]
        key = change_dict["key"]
        old_row = change_dict.get("old_row", None)
        impacted_by = change_dict.get("impacted_by", None)

        change = cls(None, coord, None, None)
        change.old_data_type = old_data_type
        change.new_data_type = new_data_type
        change.old_cell_type = old_cell_type
        change.cell_type = cell_type
        change.old_value = old_value
        change.new_value = new_value
        change.labels = labels
        change.key = key
        change.old_row = old_row
        change.impacted_by = impacted_by
        return change

    @property
    def action(self):
        if self.old_value and not self.new_value:
            return CELL_CHANGE_TYPE.DELETED
        elif self.new_value and not self.old_value:
            return CELL_CHANGE_TYPE.ADDED
        elif self.cell_type != self.old_cell_type:
            return CELL_CHANGE_TYPE.MUTATED
        return CELL_CHANGE_TYPE.CHANGED

    def dict(self):
        return {f'cell://{self.coord}': {
            "old_value": quote_not_none(self.old_value),
            "old_data_type": self.old_data_type,
            "new_data_type": self.new_data_type,
            "new_value": quote_not_none(self.new_value),
            "action": self.action.value,
            "target": f'cell://{self.coord}',
            "labels": self.labels,
            "key": self.key,
            "old_row": self.old_row,
            "cell_type": self.cell_type.value,
            "old_cell_type": self.old_cell_type.value,
            "impacted_by": self.impacted_by
        }}

    def __repr__(self):
        return self.dict()
