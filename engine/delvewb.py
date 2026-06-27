import csv
import hashlib
import shutil
from datetime import datetime, timezone
from functools import cached_property
from pathlib import Path

import openpyxl  # nopep8
from bidict import ValueDuplicationError, bidict
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.utils.cell import coordinate_from_string  # nopep8
from openpyxl.utils.cell import get_column_letter

from engine.delta import Delta
from engine.literals import DELVING_METADATA_SHEET, EMPTY_ROW_HASH_PREFIX
from engine.lsh import min_hash
from engine.utils import detect_encoding, hash_row, row_is_empty

# IMPORTANT, you must do this before importing openpyxl
# from unittest import mock  # nopep8
# Set max font family value to 100
# p = mock.patch('openpyxl.styles.fonts.Font.family.max', new=100)  # nopep8
# p.start()  # nopep8


NULL_DELTA = []
ENGINE_VERSION = 37  # INTEGER

METADATA_HEADER_ROW_IDX = 1
HEADER_ROW_NUM = 1


class DelveWorkbook:

    sheet_path: str = None

    # carl would like to rename this to openpyxlwb to remove ambiguity.
    @property
    def wb(self):
        return self._wb

    @property
    def filename(self):
        return self._filename

    @property
    def local_file_path(self):
        try:
            return self._wb._archive.filename
        except AttributeError:
            return None

    def __init__(self, sheet_path, writeable=False) -> None:
        self.writeable = writeable
        self.required_keys = {}
        self._rowhashes = None
        # Brandon wants to rename this to last_data_row or something to remove ambiguity between delvewb and openpyxl
        self._max_row = None
        self._rowhash_counts = None  # meta-data-about-the-row-hashes
        self._min_hashes = None
        self._header_rows = {}
        self.load(sheet_path)

    def close(self):
        self._wb and self._wb.close()

    def __del__(self):
        self.close()

    def add_required_keys(self, required_keys):
        self.required_keys = required_keys

    def load(self, sheet_path):
        self.sheet_path = sheet_path
        self._filename = Path(sheet_path).name
        extension = Path(sheet_path).suffix

        if extension in [".csv"]:
            wb = Workbook()
            ws = wb.active
            ws.title = "CSV"
            encoding_result = detect_encoding(sheet_path)
            with open(sheet_path, 'r', encoding=encoding_result["encoding"]) as f:
                csv_reader = csv.reader((line.replace('\0', '') for line in f), delimiter=',')
                for row in csv_reader:
                    ws.append([ILLEGAL_CHARACTERS_RE.sub(' ', x) for x in row])
            self._wb = wb
            print(f"Workbook opened from CSV {self._filename}")
        else:
            self._wb = openpyxl.load_workbook(
                sheet_path, read_only=(not self.writeable), keep_links=False, keep_vba=(extension in ['.xlsm', '.xlsb']))
            print(f"\nWorkbook opened for {self._filename}")
        if not self.writeable:
            return
        if DELVING_METADATA_SHEET not in self._wb.sheetnames:
            self._create_delving_metadata_sheet()
        delving_sheet = self._wb[DELVING_METADATA_SHEET]
        if delving_sheet.max_row == 1 and delving_sheet.max_column == 1:
            self._populate_delving_metadata_headers()

    def save(self, sheet_path=None):
        if sheet_path is None:
            sheet_path = self.sheet_path
        if DELVING_METADATA_SHEET in self._wb:
            self._wb[DELVING_METADATA_SHEET].sheet_state = 'hidden'
        self._wb.save(sheet_path)
        self.sheet_path = sheet_path

    def copy(self, writeable=True):
        if not Path(self.sheet_path).exists():
            raise FileNotFoundError("Delve Workbook attempted to copy itself when backing file is missing")
        copy_workbook = DelveWorkbook(self.sheet_path, writeable=writeable)
        return copy_workbook

    def clone(self, new_sheet_path, writeable=True):
        if not Path(self.sheet_path).exists():
            raise FileNotFoundError("Delve Workbook attempted to clone itself when backing file is missing")
        shutil.copy2(self.sheet_path, new_sheet_path)
        return DelveWorkbook(new_sheet_path, writeable=writeable)

    def mark_dirty(self):
        for x in ['hash', 'hashes']:
            if x in self.__dict__:
                del self.__dict__[x]
        self._rowhashes = None

    def _parse_address(self, address):
        sheetname, change_address = address.split("!")
        if "cell://" in change_address:
            coordinate = change_address[7:]
            return (sheetname, coordinate)
        raise Exception("Unknown delving address syntax")

    def __getitem__(self, address):
        (sheetname, coordinate) = self._parse_address(address)
        return self.wb[sheetname][coordinate]

    def __setitem__(self, address, value):
        (sheetname, coordinate) = self._parse_address(address)
        self.wb[sheetname][coordinate] = value

    def label_of_cell(self, cell, coord):
        (current_col, current_row) = coordinate_from_string(coord)
        return current_col

    def key_of_cell(self, cell, coord):
        (current_col, current_row) = coordinate_from_string(coord)
        return current_row

    def max_col(self, sheet):
        if sheet in self._max_col:
            return self._max_col[sheet]
        return None

    def max_row(self, sheet):
        if not self._max_row:
            self._max_row = {}
        if sheet in self._max_row:
            return self._max_row[sheet]

        print(f"finding max_row for {sheet}")
        highest_non_empty_row = 0
        for row_idx, row in enumerate(self.wb[sheet].rows, start=1):
            if row_is_empty(row):
                continue
            else:
                highest_non_empty_row = row_idx
        self._max_row[sheet] = highest_non_empty_row
        return highest_non_empty_row

    @cached_property
    def hash(self):
        h = hashlib.new("md5")
        for sheetname in self.wb.sheetnames:
            if sheetname == DELVING_METADATA_SHEET:
                continue
            for row in self.wb[sheetname].rows:
                for cell in row:

                    match cell.value:
                        case str() | int() | float() | bool():
                            h.update(str(cell.value).encode('utf-8'))
                        case None:
                            h.update("".encode('utf-8'))
                        case datetime():
                            h.update(cell.value.isoformat().encode('utf-8'))
                        case _:
                            # Try to do it the old way, but might raise an exception
                            h.update((cell.value and cell.value or '').encode('utf-8'))

        return h.hexdigest()

    def hashes(self, sheet):
        if not self._rowhashes:
            self._rowhashes = {}
            self._min_hashes = {}
            self._key_hashes = {}
            self._max_row = {}
            self._max_col = {}
        if sheet not in self._rowhashes:
            print(f"Makin row hashes for {sheet}")
            hash = None
            self._rowhashes[sheet] = bidict()
            self._min_hashes[sheet] = {}
            self._key_hashes[sheet] = bidict()

            highest_non_empty_row = 0
            empty_row_count = 0
            duplicate_hashes = {}
            duplicate_key_hashes = {}
            self._max_col[sheet] = self.wb[sheet].max_column
            for row_idx, row in enumerate(self.wb[sheet].rows, start=1):
                if row_is_empty(row):
                    continue

                hash = hash_row(row)
                try:
                    self._rowhashes[sheet].put(row_idx, hash)
                except ValueDuplicationError:
                    # create an entry in our dup hash
                    if hash not in duplicate_hashes.keys():
                        duplicate_hashes[hash] = 0
                    duplicate_hashes[hash] += 1
                    dupe_count = duplicate_hashes[hash]
                    self._rowhashes[sheet].put(row_idx, f"{hash}_{dupe_count}")

                self._min_hashes[sheet][row_idx] = min_hash(row)
                if self.required_keys.get(sheet):
                    hash = hash_row([row[key - 1] for key in self.required_keys.get(sheet)])
                    try:
                        self._key_hashes[sheet].put(row_idx, hash)
                    except ValueDuplicationError:
                        # create an entry in our dup hash
                        if hash not in duplicate_key_hashes.keys():
                            duplicate_key_hashes[hash] = 0
                        duplicate_key_hashes[hash] += 1
                        dupe_count = duplicate_key_hashes[hash]
                        self._key_hashes[sheet].put(row_idx, f"{hash}_{dupe_count}")

                # fill in empty rows
                if highest_non_empty_row < row_idx - 1:
                    for i in range(highest_non_empty_row + 1, row_idx):
                        empty_row_count += 1
                        self._rowhashes[sheet].put(i, f"{EMPTY_ROW_HASH_PREFIX}_{empty_row_count}")

                highest_non_empty_row = row_idx

            self._max_row[sheet] = highest_non_empty_row
        return self._rowhashes[sheet]

    def calculate_delta(self, right_delvewb, only_sheet=None):
        delta = Delta()
        return delta.calculate_delta(self, right_delvewb, only_sheet)

    def apply_delta(self, delta_str, source_wb=None, force=False):
        delta = Delta()
        return delta.apply_delta(self, delta_str, source_wb=source_wb, force=force)

    def headers(self, sheet_name):
        if sheet_name not in self._header_rows:
            sheet = self.wb[sheet_name]
            self._header_rows[sheet_name] = next(sheet.iter_rows(min_row=HEADER_ROW_NUM, max_row=HEADER_ROW_NUM, values_only=True), [])
        return self._header_rows[sheet_name]

    def compute_sheet_properties(self):
        is_copy = False
        openpyxl_wb = None
        if (not self.writeable):
            is_copy = True
            openpyxl_wb = self.copy(writeable=True).wb
        else:
            openpyxl_wb = self.wb
        sheet_names = openpyxl_wb.get_sheet_names()
        sheets = []
        for sheet_name in sheet_names:
            if sheet_name == DELVING_METADATA_SHEET:
                continue
            columns = {}
            sheet = openpyxl_wb[sheet_name]
            header_row = self.headers(sheet_name)
            for column_index in range(1, sheet.max_column + 1):
                column_letter = get_column_letter(column_index)
                column_width = sheet.column_dimensions[column_letter].width
                columns[column_letter] = {"width": column_width, "header": header_row[column_index - 1]}
            sheets.append({
                "target": sheet_name,
                "columns": columns,
                "column_count": sheet.max_column,
                "row_count": sheet.max_row
            })
        if is_copy:
            del openpyxl_wb
        return sheets

    def _create_delving_metadata_sheet(self):
        delvsheet = self._wb.create_sheet(DELVING_METADATA_SHEET)
        delvsheet.sheet_state = 'hidden'

    def _populate_delving_metadata_headers(self):
        delvsheet = self._wb[DELVING_METADATA_SHEET]
        # Carl WIP. I'd like to include comment rows at the top of the metadata spreadsheet.
        # delvsheet.append(["Delving Workbook Metadata"])
        # delvsheet.append([f"Created with Engine Version {ENGINE_VERSION} at {datetime.now(timezone.utc).isoformat()}"])
        delvsheet.append(["type", "sub_type", "id", "sub_id", "sheet_name", "value", "label", "data_type", "format_type"])
        self.set_metadata_timestamp()
        self.set_engine_version()

    def _get_delving_headers(self):
        headers = {}
        for row in self._wb[DELVING_METADATA_SHEET].iter_rows(min_row=METADATA_HEADER_ROW_IDX, max_row=METADATA_HEADER_ROW_IDX):
            for col_idx, cell in enumerate(row, 1):
                if cell.value:
                    headers[cell.value] = {
                        "coordinate": cell.coordinate,
                        "column_letter": get_column_letter(col_idx),
                        "col_idx": col_idx,
                    }
        return headers

    def set_metadata_row(
            self, type=None, sub_type=None,
            id=None, sub_id=None, sheet_name=None,
            value=None, label=None, data_type=None,
            format_type=None):
        # metadata keyed on type, sub_type, id, sub_id, sheet_name
        # data in: = value, label, data_type, format_type
        # NB: all data is stored in excel as strings, which may or may not be what you want.
        # Carl WIP: maybe replace with a key_dict and value_dict to make the interface more legible.
        headers = self._get_delving_headers()
        sheet = self._wb[DELVING_METADATA_SHEET]
        for row in iter(sheet.iter_rows(min_row=(METADATA_HEADER_ROW_IDX + 1))):
            record = {}
            for header in headers.keys():
                record[header] = row[headers[header]["col_idx"] - 1].value
            if all([record["type"] == type,
                    record["sub_type"] == sub_type,
                    record["id"] == id,
                    record["sub_id"] == sub_id,
                    record["sheet_name"] == sheet_name]):
                row[headers["value"]["col_idx"] - 1].value = value
                row[headers["label"]["col_idx"] - 1].value = label
                row[headers["data_type"]["col_idx"] - 1].value = data_type
                row[headers["format_type"]["col_idx"] - 1].value = format_type
                return
        # Carl WIP: we have abstract header locations above, and we hard code here.
        # replace with dict structure to match given headers.
        sheet.append([type, sub_type, id, sub_id, sheet_name, value, label, data_type, format_type])

    def get_metadata_row(self, type=None, sub_type=None, id=None, sub_id=None, sheet_name=None):
        headers = self._get_delving_headers()
        sheet = self._wb[DELVING_METADATA_SHEET]
        for row in iter(sheet.iter_rows(min_row=(METADATA_HEADER_ROW_IDX + 1))):
            record = {}
            for header in headers.keys():
                record[header] = row[headers[header]["col_idx"] - 1].value
            if all([record["type"] == type,
                    record["sub_type"] == sub_type,
                    record["id"] == id,
                    record["sub_id"] == sub_id,
                    record["sheet_name"] == sheet_name]):
                return record
        return {}

    def set_metadata_timestamp(self):
        self.set_metadata_row(type="global", sub_type="iso_timestamp", id="creation_timestamp",
                              value=datetime.now(timezone.utc).isoformat())

    def get_metadata_timestamp(self):
        creation_date_data = self.get_metadata_row(type="global", sub_type="iso_timestamp", id="creation_timestamp")
        if not creation_date_data:
            return None
        return creation_date_data["value"]

    def set_engine_version(self):
        self.set_metadata_row(type="global", sub_type="version_string", id="engine_version", value=ENGINE_VERSION)

    def get_engine_version(self):
        version_data = self.get_metadata_row(type="global", sub_type="version_string", id="engine_version")
        if not version_data:
            return None
        return version_data["value"]

    def set_post_id_metadata(self, post_id):
        self.set_metadata_row(type="global", sub_type="id", id="post_id", value=post_id)

    def get_post_id_metadata(self):
        post_data = self.get_metadata_row(type="global", sub_type="id", id="post_id")
        if not post_data:
            return None
        return post_data["value"]
