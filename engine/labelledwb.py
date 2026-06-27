import json
from functools import cached_property

import openpyxl
import rule_engine
from openpyxl.utils.cell import coordinate_from_string, get_column_letter

from engine.literals import DELVING_METADATA_SHEET

from .delvewb import DelveWorkbook

context = rule_engine.Context(resolver=rule_engine.resolve_attribute)


class LabelledWB(DelveWorkbook):

    @property
    def wb_calcd(self):
        return self._wb_calcd

    def mark_dirty(self):
        if 'semantics' in self.__dict__:
            del self.semantics
        super().mark_dirty()

    def load(self, *args, **kwargs):
        super().load(*args, **kwargs)
        self._wb_calcd = openpyxl.load_workbook(
            self.sheet_path, data_only=True, read_only=(not self.writeable), keep_links=False, keep_vba=True)

    @cached_property
    def semantics(self):
        semantics = {}
        headers = self._get_delving_headers()
        for row in iter(self._wb_calcd[DELVING_METADATA_SHEET].iter_rows(min_row=2)):
            record = {}
            for header in headers.keys():
                record[header] = row[headers[header]["col_idx"] - 1].value
                if record[header] is None:
                    record[header] = "--"
            if not record["sheet_name"] in semantics:
                semantics[record["sheet_name"]] = {}
            if record["type"] == "label":
                # For each label, generate a rule, set up for resolving with
                semantics[record["sheet_name"]][record["id"]] = {
                    "rule": rule_engine.Rule(record["value"], context=context),
                    "rule_text": record["value"],
                    "id": record["id"],
                    "label": record["label"],
                    "subtype": record["sub_type"]
                }
            if record["type"] == "key":
                semantics[record["sheet_name"]]["key"] = {
                    "id": record["id"],
                    "columns": record['value'].split(",")
                }
        return semantics

    def semantic_hash(self):
        """We use a simple contatenation of the semantic labels for edit distance."""
        def default_j(obj):
            return "--"
        return json.dumps(self.semantics,
                          default=default_j,
                          skipkeys=True,
                          separators=(" ", " "),
                          sort_keys=True).replace(
            "\"", "").replace(
            "[", "").replace(
            "]", "")

    def label_of_cell(self, cell, coord):
        sheet = cell.parent
        labels = {"column": [], "key": []}
        if sheet.title not in self.semantics:
            return labels
        for _id, label in self.semantics[sheet.title].items():
            if "rule" in label and label["rule"].matches(cell):
                labels[label["subtype"]].append(label["label"])
        return labels

    def key_of_cell(self, cell, coord):
        sheet = cell.parent
        key = {}
        if sheet.title not in self.semantics:
            return key
        pk = self.semantics[sheet.title]["key"]
        for col in pk["columns"]:
            col_key = self.get_cell_by_header_and_row(
                sheet.title, col, cell.row)
            key[col] = col_key and col_key.value or None
        return key

    def get_cell_by_header_and_row(self, sheet_name, header_id, row_num):
        """Takes a semantic label id for header, and a row num (1-indexed)"""
        rule_text = f"{self.semantics[sheet_name][header_id]['rule_text']} and row == {row_num}"
        rule = rule_engine.Rule(rule_text, context=context)
        for row in self._wb[sheet_name].iter_rows():
            for cell in row:
                if rule.matches(cell):
                    return cell
        return None
