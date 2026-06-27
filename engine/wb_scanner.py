import datetime
from pathlib import Path
from typing import Any, Dict, Union

import humanize
from anonsheet import AnonSheet
from fastapi.encoders import jsonable_encoder
from openpyxl import Workbook
from openpyxl.packaging.core import DocumentProperties
from openpyxl.utils.cell import get_column_letter
from typing_extensions import Self

from api.models import utc_now_str
from api.utils import hash_file_at_path
from engine.literals import (DELVING_METADATA_SHEET, EXCEL_FILE_EXTENSIONS,
                             EXCEL_MIME_TYPES, SUPPORTED_FILE_EXTENSIONS,
                             FileTypeNotSupported)
from engine.utils import (get_human_file_type, guess_mime_type_from_filename,
                          humanize_snake_to_sentence, humanize_value,
                          load_workbook)
from engine.xml_document_parser import xml_document_parser as xdp

SCANNER_VERSION = 3


def cell_colours_match(cell):
    if cell.fill.patternType is None and (cell.font.color.rgb == "00FFFFFF" or cell.font.color.index == 0):
        return True
    return False


class WorkbookScanner():
    filepath: str
    wb: Workbook
    app_properties: dict
    custom_properties: dict
    file_hash: str
    mime_type: str
    scanner_version: int = -1
    scan_types = set()

    def __init__(self, filepath: Union[str, Path], override_filename: str = None, include_raw: bool = False, mime_type: str = None):

        file_ext = Path(filepath).suffix or None
        if file_ext not in SUPPORTED_FILE_EXTENSIONS:
            raise FileTypeNotSupported(f"Workbook scanner only supports {SUPPORTED_FILE_EXTENSIONS} files, not {file_ext}")

        expected_mime_type = guess_mime_type_from_filename(filepath)
        self.mime_type = mime_type or expected_mime_type

        if self.mime_type != expected_mime_type:
            print(
                f"Warning: Mismatch between expected mime type and actual mime type for {filepath}. Expected: {expected_mime_type}, actual: {self.mime_type}")

        self.wb: Workbook = load_workbook(filepath)
        self.ro_wb: Workbook = load_workbook(filepath, read_only=True)
        self.filepath = filepath
        self.file_hash = hash_file_at_path(filepath)

        if file_ext in EXCEL_FILE_EXTENSIONS and self.mime_type in EXCEL_MIME_TYPES:
            self.app_properties = xdp.parse_app_properties(self.ro_wb)
            self.custom_properties = xdp.parse_custom_properties(self.ro_wb)
        else:
            # Non-Excel files don't have app properties
            self.app_properties = {}
            self.custom_properties = {}

        self._wb_summary = {}
        self._pii_report = {"sheets": []}

        self.__override_filename = override_filename
        self.__include_raw = include_raw

    def complete_scan(self) -> Self:
        self.summary_scan(keep_open=True)
        self.pii_scan(keep_open=True)
        self.close()
        return self

    def summary_scan(self, keep_open=False) -> Self:
        self.read_file_properties()
        self.read_sheet_properties()
        if not keep_open:
            self.close()
        self.scanner_version = SCANNER_VERSION
        self.scan_types.add("summary")
        return self

    def pii_scan(self, keep_open=False) -> Self:
        results = AnonSheet(self.wb).scan().scan_results
        for sheet_name, sheet_results in results.items():
            if sheet_name == DELVING_METADATA_SHEET:
                continue
            if (sheet_results is None or len(sheet_results['_summary']) == 0):
                continue
            self._pii_report["sheets"].append({
                "title": sheet_name,
                "summary": sheet_results.pop('_summary', {}),
                "results": sheet_results
            })
        if not keep_open:
            self.close()

        self.scan_types.add("pii")

    def close(self):
        self.wb.close()
        self.wb = None
        self.ro_wb.close()
        self.ro_wb = None

    @property
    def sheet_properties(self) -> Dict[str, Any]:
        if not self._wb_summary.get("sheets"):
            self.read_sheet_properties()
        return self._wb_summary['sheets']

    @property
    def document_properties(self) -> DocumentProperties:
        if not self.wb:
            return None
        return self.wb.properties

    def read_sheet_properties(self):
        self._wb_summary["sheets"] = []
        for _, sheet in enumerate(self.wb.worksheets):
            if sheet.title == DELVING_METADATA_SHEET:
                continue
            new_sheet = {}
            new_sheet["title"] = sheet.title
            new_sheet["data_rows"] = sheet.max_row
            new_sheet["hidden_rows"] = self.find_hidden_rows(sheet)
            new_sheet["hidden_cols"] = self.find_hidden_cols(sheet)
            if sheet.sheet_state == "hidden":
                new_sheet["hidden"] = True
            self._wb_summary["sheets"].append(new_sheet)

        return self._wb_summary["sheets"]

    def find_hidden_rows(self, ws):
        hidden_rows_count = 0
        for idx in range(0, ws.max_row, 1):
            if ws.row_dimensions[idx].hidden is True:
                hidden_rows_count += 1
        return hidden_rows_count

    def find_hidden_cols(self, ws):
        hidden_cols_count = 0
        for idx in range(1, ws.max_column, 1):
            column = get_column_letter(idx)
            if ws.column_dimensions[column].hidden is True:
                hidden_cols_count += 1
        return hidden_cols_count

    def read_file_properties(self):
        file_type, mime_type_is_valid, mime_type_matches = get_human_file_type(self.filepath, self.mime_type)

        author = self.document_properties.creator if self.document_properties.creator != "openpyxl" else None

        date_created = None
        date_modified = None
        date_accessed = None
        try:
            stat = Path(self.filepath).stat()
            try:
                # st_birthtime is only available on macOS (Darwin) and some Linux distributions.
                date_created = datetime.datetime.fromtimestamp(stat.st_birthtime)
            except AttributeError:
                date_created = datetime.datetime.fromtimestamp(stat.st_ctime)

            # returns the date/time when the file was last modified, updated, or changed by the system.
            date_modified = datetime.datetime.fromtimestamp(stat.st_mtime)
            date_accessed = datetime.datetime.fromtimestamp(stat.st_atime)  # returns the date/time the file was last accessed by a user.
        except Exception as e:
            print(f"Unable to get file creation and modification dates for {self.filepath}. Error: {e}")

        if self.mime_type in EXCEL_MIME_TYPES:
            date_created = self.document_properties.created
            date_modified = self.document_properties.modified

        self._wb_summary['metadata'] = WorkbookProperties({
            "filename": Path(self.filepath).name,
            "ext": Path(self.filepath).suffix,
            "file_type": file_type,
            "mime_type": self.mime_type,
            "mime_type_is_valid": mime_type_is_valid,
            "mime_type_matches_file_ext": mime_type_matches,
            "file_size": Path(self.filepath).stat().st_size,
            "application": self.app_properties.get("Application", 'Unknown'),
            "excel_version": self.app_properties.get("AppVersion", None),
            "date_created": date_created,
            "date_modified": date_modified,
            "date_accessed": date_accessed,
            "date_printed": self.document_properties.lastPrinted,
            "title": self.document_properties.title,
            "subject": self.document_properties.subject,
            "author": author,
            "last_modified_by": self.document_properties.last_modified_by,
            "manager": self.app_properties.get("Manager", None),
            "company": self.app_properties.get("Company", None),
            "category": self.document_properties.category,
            "keywords": self.document_properties.keywords,
            # "comments": self.wb.properties.comments,
            # "hyperlink_base": self.wb.properties.hyperlink_base,
            "total_worksheets": len(self.wb.worksheets),
            "total_hidden_worksheets": len([sheet for sheet in self.wb.worksheets if sheet.sheet_state == "hidden"]),
        })

        return self._wb_summary

    def detect_macros(self):
        if self.wb.vba_archive is None:
            return False
        return True

    def dict(self, override_filename: str = None, include_raw: bool = False, include_pii: bool = True) -> Dict[str, Any]:

        override_filename = override_filename or self.__override_filename
        include_raw = include_raw or self.__include_raw

        payload = {
            "metadata": self._wb_summary['metadata'].to_display(),
            "sheets": jsonable_encoder(self._wb_summary['sheets']),
            "custom_properties": jsonable_encoder(self.custom_properties),
            "date_scanned": utc_now_str(),
            "filename": override_filename or self._wb_summary['metadata']['filename'],
            "mime_type": self._wb_summary['metadata']['mime_type'],
            "scanner_version": self.scanner_version,
        }

        if (override_filename):
            payload['metadata']['Filename'] = override_filename

        if include_raw:
            payload['raw_metadata'] = {}
            payload['raw_metadata']['app_properties'] = jsonable_encoder(self.app_properties),
            payload["raw_metadata"] = jsonable_encoder(self._wb_summary['metadata'])
            payload['raw_metadata']['original_filename'] = override_filename
            payload["raw_metadata"].pop("Filename", None)

        if include_pii:
            for sheet in payload['sheets']:
                pii_report = next((s for s in self._pii_report['sheets'] if s['title'] == sheet['title']), None)
                exclude = ['title']
                sheet['pii_detected'] = dict([(k, v) for k, v in pii_report.items() if k not in exclude]) if pii_report else False

        return payload


class WorkbookProperties():

    file_size = 0
    mime_type = None
    mime_type_is_valid = False
    mime_type_matches_file_ext = False
    ext = None

    def __init__(self, props: dict = None):
        if props is None:
            props = {}
            return
        self.__dict__.update(props)

    def __repr__(self):
        return str(self.__dict__)

    def __str__(self):
        return str(self.__dict__)

    def __getitem__(self, key):
        return self.__dict__.get(key, None)

    def __setitem__(self, key, value):
        self.__dict__[key] = value

    def __delitem__(self, key):
        self.__dict__.pop(key, None)

    def file_size_human(self, fmt: str = "%.1f"):
        if not self.file_size:
            print("No file size for this workbook")
            return None
        return humanize.naturalsize(self.file_size, format=fmt)

    def to_display(self,):
        display_dict = {}
        __exclude__ = ["mime_type_is_valid", "mime_type_matches_file_ext", "ext"]
        for key, value in self.__dict__.items():
            if key in __exclude__ or value is None:
                continue
            v = humanize_value(value)
            k = humanize_snake_to_sentence(key)
            if key == "file_size":
                display_dict['File size'] = self.file_size_human()
            elif key == "date_created":
                display_dict['Created'] = date_to_str(v)
            elif key == "date_modified":
                display_dict['Modified'] = date_to_str(v)
            elif key == "date_printed":
                display_dict['Last printed'] = date_to_str(v)
            elif key == "last_modified_by":
                display_dict['Last saved by'] = date_to_str(v)
            elif key == "mime_type":
                if self.mime_type_is_valid is False:
                    display_dict['MIME type'] = f"Invalid: {value}"
                elif self.mime_type_matches_file_ext is False:
                    display_dict['MIME type'] = f"Does not match {self.ext} file extension"
                else:
                    display_dict['MIME type'] = 'OK'
            else:
                display_dict[k] = date_to_str(v)
        return display_dict


def date_to_str(value):
    if isinstance(value, datetime.datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    elif isinstance(value, datetime.date):
        return value.strftime("%Y-%m-%d")
    elif isinstance(value, datetime.time):
        return value.strftime("%H:%M:%S")
    else:
        return value
