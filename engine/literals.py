MIME_TYPE_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MIME_TYPE_XLSM = "application/vnd.ms-excel.sheet.macroenabled.12"
MIME_TYPE_CSV = "text/csv"

DELVING_METADATA_SHEET = "_delving"
EMPTY_ROW_HASH_PREFIX = "EMPTY"
SUPPORTED_FILE_EXTENSIONS = [".xlsx", ".xlsm", ".csv"]
EXCEL_FILE_EXTENSIONS = [".xlsx", ".xlsm"]
EXCEL_MIME_TYPES = [MIME_TYPE_XLSX, MIME_TYPE_XLSM]
PLAIN_TEXT_FILE_EXTENSIONS = [".csv", ".csv"]


class FileTypeNotSupported(Exception):
    ...
