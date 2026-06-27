import datetime

import openpyxl
# from anonsheet import AnonSheet
from openpyxl.utils.cell import get_column_letter  # nopep8

from engine.delvewb import DelveWorkbook


class CleanCopy(DelveWorkbook):

    def load(self, sheet_path):
        super().load(sheet_path)
        self.wb_values = openpyxl.load_workbook(sheet_path, data_only=True)

    def flatten_formulas(self):
        for ws in self.wb:
            if ws.title == "_delving":
                continue
            for row in ws.iter_rows():
                for cell in row:
                    if cell.value:
                        cell.value = self.wb_values[ws.title][cell.coordinate].value

    def remove_hidden_sheets(self):
        for ws in self.wb:
            if ws.sheet_state == "hidden":
                self.wb.remove_sheet(ws)

    def remove_hidden_rows(self):
        for ws in self.wb:
            self.remove_hidden_rows_per_sheet(ws)

    def remove_hidden_rows_per_sheet(self, ws):
        for idx in range(ws.max_row, 0, -1):
            if ws.row_dimensions[idx].hidden is True:
                ws.row_dimensions[idx].hidden = False
                ws.delete_rows(idx, 1)

    def remove_hidden_columns(self):
        for ws in self.wb:
            self.remove_hidden_columns_per_sheet(ws)

    def remove_hidden_columns_per_sheet(self, ws):
        for idx in range(ws.max_column, 0, -1):
            column = get_column_letter(idx)
            if ws.column_dimensions[column].hidden is True:
                ws.column_dimensions[column].hidden = False
                ws.delete_cols(idx, 1)

    def cell_colours_match(self, cell):
        if cell.fill.patternType is None and (cell.font.color.rgb == "00FFFFFF" or cell.font.color.index == 0):
            return True
        return False

    def remove_white_text(self):
        for ws in self.wb:
            if ws.title == "_delving":
                continue
            for row in ws.iter_rows():
                for cell in row:
                    if self.cell_colours_match(cell):
                        cell.value = None

    def remove_metadata(self, **kwargs):
        # This repeated code is because the change_report uses load_workbook which is not a Delveworkbook
        if 'change_report' in kwargs:
            for prop, value in self.properties.__dict__.items():
                if self.properties.__dict__[prop] is not None:
                    if isinstance(self.properties.__dict__[prop], str):
                        self.properties.__dict__[prop] = ""
                    if isinstance(self.properties.__dict__[prop], datetime.datetime):
                        self.properties.__dict__[prop] = datetime.datetime(1900, 1, 1)
            return

        for prop, value in self.wb.properties.__dict__.items():
            if self.wb.properties.__dict__[prop] is not None:
                if isinstance(self.wb.properties.__dict__[prop], str):
                    self.wb.properties.__dict__[prop] = ""
                if isinstance(self.wb.properties.__dict__[prop], datetime.datetime):
                    self.wb.properties.__dict__[prop] = datetime.datetime(1900, 1, 1)

    def redact(self, options: dict = {}):
        # self._wb = AnonSheet(self.wb, options=options).redact().out_wb
        return self

    def anonymize(self, options: dict = {}):
        # self._wb = AnonSheet(self.wb, options=options).anonymize().out_wb
        return self
