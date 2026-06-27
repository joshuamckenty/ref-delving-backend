""" Generates a summary of a history of versions"""


from pathlib import Path
from typing import List

from openpyxl import Workbook

from engine.delvewb import DelveWorkbook
from engine.utils import copy_sheet, load_workbook


class TrendReporter:

    def __init__(self) -> None:
        template_path = Path(__file__).parent / "trend_report_template.xlsx"
        self.report: Workbook = load_workbook(template_path)

    def generate(self, workbooks: List[DelveWorkbook], file_path, linkback_url):
        tab_list = []
        for idx, workbook in enumerate(workbooks, 1):
            for sheet_name in workbook.wb.sheetnames:
                if sheet_name == "_delving":
                    continue
                new_tab = f"{idx}-{sheet_name}"
                self.report.create_sheet(new_tab)
                copy_sheet(workbook.wb[sheet_name], self.report[new_tab])
                tab_list.append(f"\"{new_tab}\"")
        flattened_tablist = ", ".join(tab_list)
        tab_list_field = f"={{{flattened_tablist}}}"
        self.report["Assumps"]["B2"].value = tab_list_field
        self.report.save(file_path)
