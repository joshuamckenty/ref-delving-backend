import csv
import json
from pathlib import Path

import pytest

from engine import CleanCopy, DelveWorkbook, LabelledWB

path = Path(__file__).resolve().parents[0] / "../fixtures"

for wb in path.glob("labelled/*.xlsx"):
    wb_name = wb.name.replace(".", "_")[:-5]

    @pytest.fixture(scope="session")
    def fetcher(wb_copy=wb):
        return LabelledWB(str(wb_copy))

    locals()[wb_name] = fetcher

for wb in path.glob("redaction/*.xlsm"):
    wb_name = wb.name.replace(".", "_")[:-5]

    @pytest.fixture(scope="session")
    def fetcher(wb_copy=wb):
        return CleanCopy(str(wb_copy), writeable=True)

    locals()[wb_name] = fetcher

globs = ["raw/*.xlsx", "performance/*.xlsx", "context/*.xlsx", "structure/*.xlsx", "real_world/*.xlsx", "pagination/*.xlsx",
         "change_types/*.xlsx", "data_types/*.xlsx", "review/*.xlsx", "formulas/*.xlsx", "row_moves/*.xlsx", "clean_copy/*.xlsx",
         "fuzzy/*.xlsx"]
for glob in globs:
    for wb in path.glob(glob):
        wb_name = wb.name.replace(".", "_")[:-5]

        if wb_name.startswith("~$"):
            continue

        @pytest.fixture(scope="session")
        def fetcher(wb_copy=wb):
            return DelveWorkbook(str(wb_copy))

        locals()[wb_name] = fetcher

for glob in ["deltas/*.json"]:
    for deltafile in path.glob(glob):
        file_name = deltafile.name.replace(".", "_")[:-5]

        @pytest.fixture(scope="session")
        def fetcher(wb_copy=deltafile):
            return json.loads(open(str(wb_copy), "r").read())

        locals()[file_name] = fetcher

for glob in ["csv/*.csv", "reporting/*.csv"]:
    for csvfile in path.glob(glob):
        csv_name = csvfile.name.replace(".", "_")[:-4]

        @pytest.fixture(scope="session")
        def fetcher(csv_copy=csvfile):
            return DelveWorkbook(str(csv_copy), writeable=True)

        locals()[csv_name] = fetcher
