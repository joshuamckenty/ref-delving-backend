
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image
from openpyxl.styles import (Alignment, Border, Color, Font, NamedStyle,
                             PatternFill, Side)
from openpyxl.utils.cell import (column_index_from_string, coordinate_to_tuple,
                                 get_column_letter)

from engine.cell_change import (CellChange, is_formula, typed_quoted_value,
                                unquote_not_none)
from engine.clean_copy import CleanCopy
from engine.delvewb import DelveWorkbook
from engine.utils import copy_cell

RIGHT_POST_HEADER_ROW_NUM = 1
TEMPLATE_ROW_OFFSET = 2
TEMPLATE_COL_OFFSET = 4
LINE_HEIGHT = 17
SUMMARY_SHEET_NUM_SHEETS_ROW = 2
SUMMARY_SHEET_CHANGES_ROW = 3


def change_summary_for_cell(cell_dict):
    cell_change = CellChange.from_dict(cell_dict)
    match cell_change.action.value:
        case 'added':
            return f"{cell_change.coord}: {cell_change.new_value} was added"
        case 'deleted':
            return f"{cell_change.coord}: {cell_change.old_value} was deleted"
        case 'changed':
            return f"{cell_change.coord}: changed from {cell_change.old_value} to {cell_change.new_value}"
        case "mutated":
            return f"{cell_change.coord}: mutated from {cell_change.old_value} to {cell_change.new_value}"


class ChangeReporter:

    def __init__(self) -> None:
        template_path = Path(__file__).parent / "change_report_template.xlsx"
        self.change_report: DelveWorkbook = load_workbook(template_path)

    # TODO: put the styles in a better location.
    green = "00339966"
    font = Font(bold=True)
    med = Side(style="medium", color=green)
    border = Border(left=med, right=med, top=med, bottom=med)
    named_style = NamedStyle(name="cell_change", font=font, border=border)
    excel_idx_fill_grey = PatternFill(start_color="00C0C0C0", end_color="00C0C0C0", fill_type='solid')

    change_report_row_idx = 0

    def add_delete_to_changelog(self, changelog_sheet, row_change):
        changelog_sheet.append(["DELETE", "Row deleted", row_change['prev_idx'], "N/A"])
        self.change_report_row_idx += 1
        for (cell_key, raw_cell_change) in row_change["cells"].items():
            cell_change = CellChange.from_dict(raw_cell_change)
            report_col_idx = column_index_from_string(cell_change.labels) + TEMPLATE_COL_OFFSET
            report_cell = changelog_sheet.cell(row=self.change_report_row_idx, column=report_col_idx)
            report_cell.value = str(cell_change.old_value) if is_formula(cell_change.old_value) else cell_change.old_value
            if report_cell.data_type == 'f':
                report_cell.data_type = 's'

    def add_insert_to_changelog(self, changelog_sheet, changeset, row_change):
        changelog_sheet.append(["INSERT", "New row", "N/A", row_change['curr_idx']])
        self.change_report_row_idx += 1
        row_inserts_cells = [ch for ch in changeset["changes"].values() if row_change['curr_idx'] == ch["key"]]  # JMC FIX
        for raw_cell_change in row_inserts_cells:
            cell_change = CellChange.from_dict(raw_cell_change)
            report_col_idx = column_index_from_string(cell_change.labels) + TEMPLATE_COL_OFFSET
            report_cell = changelog_sheet.cell(row=self.change_report_row_idx, column=report_col_idx)
            report_cell.value = str(cell_change.new_value) if is_formula(cell_change.new_value) else cell_change.new_value
            if report_cell.data_type == 'f':
                report_cell.data_type = 's'

    def map_nodes_by_rows(self, changeset, node_type="context"):
        cells_by_rows = {}
        for node in changeset[node_type].values():
            if not cells_by_rows.get(node["key"]):
                cells_by_rows[node["key"]] = []
            cells_by_rows[node["key"]].append(node)
        return cells_by_rows

    def add_moved_to_changelog(self, changelog_sheet, changes_by_rows, context_by_rows, row_change):
        self.change_report_row_idx += 1
        changed_cells = changes_by_rows.get(row_change['key'], [])
        context_cells = context_by_rows.get(row_change['key'], [])
        row_cells = changed_cells + context_cells
        changelog_sheet.append(
            [changed_cells and "CHANGED" or "MOVED", "", row_change['prev_idx'], row_change['curr_idx']])
        cell_changes_desc = [f"Reordered from row {unquote_not_none(row_change['prev_idx'])} to {unquote_not_none(row_change['curr_idx'])}"]
        for idx, cell_change in enumerate(row_cells):
            report_col_idx = column_index_from_string(cell_change["labels"]) + TEMPLATE_COL_OFFSET
            cell_value = unquote_not_none(cell_change['value']) if cell_change['action'] in [
                'context', "sheet_context"] else unquote_not_none(cell_change['new_value'])
            report_cell = changelog_sheet.cell(row=self.change_report_row_idx, column=report_col_idx)
            report_cell.value = str(cell_value) if is_formula(cell_value) else cell_value
            if report_cell.data_type == 'f':
                report_cell.data_type = 's'
            if cell_change['action'] in ['added', 'deleted', 'mutated', 'changed']:
                changelog_sheet.cell(row=self.change_report_row_idx, column=report_col_idx).style = self.named_style

            if cell_change['action'] not in ['context', "sheet_context"]:
                cell_changes_desc.append(change_summary_for_cell(cell_change))
            changelog_sheet.cell(row=self.change_report_row_idx, column=2).value = "\r\n".join(cell_changes_desc)
            changelog_sheet.cell(row=self.change_report_row_idx, column=2).alignment = Alignment(vertical='top', wrap_text=True)
            changelog_sheet.row_dimensions[self.change_report_row_idx].height = LINE_HEIGHT * len(cell_changes_desc)

    def add_rows_with_cell_changes_to_changelog(self, changelog_sheet, changeset, row_idx):
        change_description = []
        col_idxs_with_changes = []
        row_change_type = "CHANGED"
        old_row = ""
        cell_changes_desc = ""
        row_cells = [row_change_type, cell_changes_desc, old_row, row_idx]
        formula_col_idxs = []
        col_idx = 0
        while True:
            col_idx += 1
            col_letter = get_column_letter(col_idx)
            target = f'cell://{col_letter}{row_idx}'
            try:
                cell = changeset["context"][target]
            except:
                break
            if is_formula(unquote_not_none(cell["value"])):
                formula_col_idxs.append(col_idx)
            row_cells.append(unquote_not_none(cell["value"]))

            if target in changeset["changes"]:
                cell = changeset["changes"][target]
                col_idxs_with_changes.append(col_idx)
                change_description.append(change_summary_for_cell(cell))
                if "old_row" in cell and old_row == "":
                    row_cells[2] = cell["old_row"]

        row_cells[1] = "\r\n".join(change_description)
        changelog_sheet.append(row_cells)
        self.change_report_row_idx += 1
        self.style_change_notes_col(changelog_sheet, change_description, self.change_report_row_idx,)
        self.style_changed_cells(changelog_sheet, col_idxs_with_changes, self.change_report_row_idx,)
        self.escape_formula_cells(changelog_sheet, formula_col_idxs, self.change_report_row_idx,)

    def add_summary_sheet_info(self, change_report_linkback_url, delta):
        summary_sheet = self.change_report["Summary"]
        summary_sheet.cell(row=1, column=5).hyperlink = change_report_linkback_url
        number_of_sheets = len(delta)
        inserted_rows = 0
        deleted_rows = 0
        moved_rows = 0
        cell_changes = 0
        formula_changes = 0
        changed_sheets = 0
        for i in range(number_of_sheets):
            if delta[i]["action"] == 'changed':
                changed_sheets += 1
            deleted_rows += delta[i]["summary"]["row_changes"]['deleted']
            inserted_rows += delta[i]["summary"]["row_changes"]['inserted']
            moved_rows += delta[i]["summary"]["row_changes"]['moved']
            cell_changes += sum(delta[i]["summary"]["cell_changes"]["data"].values())
            formula_changes += sum(delta[i]["summary"]["cell_changes"]["formula"].values())

        summary_sheet.cell(row=SUMMARY_SHEET_NUM_SHEETS_ROW, column=1).value = f"{changed_sheets}/{number_of_sheets}"
        summary_sheet.cell(row=SUMMARY_SHEET_CHANGES_ROW, column=2).value = f"{deleted_rows} {'row' if deleted_rows==1 else 'rows'} deleted"
        summary_sheet.cell(row=SUMMARY_SHEET_CHANGES_ROW,
                           column=3).value = f"{inserted_rows} {'row' if inserted_rows==1 else 'rows'} inserted"
        summary_sheet.cell(row=SUMMARY_SHEET_CHANGES_ROW, column=4).value = f"{moved_rows} {'row' if moved_rows==1 else 'rows'} moved"
        summary_sheet.cell(row=SUMMARY_SHEET_CHANGES_ROW,
                           column=5).value = f"{formula_changes} formula {'change' if formula_changes==1 else 'changes'} "
        summary_sheet.cell(row=SUMMARY_SHEET_CHANGES_ROW,
                           column=6).value = f"{cell_changes} other cell {'change' if cell_changes==1 else 'changes'}"

    def add_sheet_column_headers(self, changeset, changelog_sheet, template_for_right_post_headers, template_for_col_letters):
        col_idx = TEMPLATE_COL_OFFSET + 1
        while True:
            target_col_letter = get_column_letter(col_idx - TEMPLATE_COL_OFFSET)
            target = f'cell://{target_col_letter}{RIGHT_POST_HEADER_ROW_NUM}'
            try:
                cell = changeset["context"][target]
            except:
                break

            self.add_col_letter_header(template_for_col_letters, changelog_sheet, col_idx, target_col_letter)
            self.add_right_post_header(template_for_right_post_headers, changelog_sheet, col_idx, value=unquote_not_none(cell["value"]))
            col_idx += 1

    def add_col_letter_header(self, template_for_col_letters, changelog_sheet, col_idx, col_letter):
        copy_cell(template_for_col_letters, changelog_sheet, r=0, c=col_idx - 1)
        col_letter_cell = changelog_sheet[f"{get_column_letter(col_idx)}1"]
        col_letter_cell.value = f"{col_letter} "
        col_letter_cell.alignment = Alignment(horizontal='center')

    def add_right_post_header(self, template_for_right_post_headers, changelog_sheet, col_idx, value):
        # copy_cell is zero indexed
        copy_cell(template_for_right_post_headers, changelog_sheet, r=1, c=col_idx - 1)
        changelog_sheet.cell(row=2, column=col_idx).value = value

    def style_excel_prev_and_curr_idx_cols(self, changelog_sheet, row_idx):
        excel_col_prev_cell = changelog_sheet.cell(row=row_idx, column=3)
        excel_col_curr_cell = changelog_sheet.cell(row=row_idx, column=4)
        excel_col_prev_cell.fill = self.excel_idx_fill_grey
        excel_col_prev_cell.alignment = Alignment(horizontal='center')
        excel_col_curr_cell.fill = self.excel_idx_fill_grey  # TODO: This needs to be the torqoise colour found within the template
        excel_col_curr_cell.alignment = Alignment(horizontal='center')

    def style_change_notes_col(self, changelog_sheet, change_description, current_row):
        changelog_sheet.cell(current_row, column=2).alignment = Alignment(vertical='bottom', wrap_text=True)
        changelog_sheet.row_dimensions[current_row].height = LINE_HEIGHT * len(change_description)
        self.style_excel_prev_and_curr_idx_cols(changelog_sheet, current_row)

    def style_changed_cells(self, changelog_sheet, col_idxs_with_changes, current_row):
        for col_idx in col_idxs_with_changes:
            report_col_idx = col_idx + TEMPLATE_COL_OFFSET
            changelog_sheet.cell(row=current_row, column=report_col_idx).style = self.named_style

    def escape_formula_cells(self, changelog_sheet, formula_col_idxs, current_row):
        for col_idx in formula_col_idxs:
            report_col_idx = col_idx + TEMPLATE_COL_OFFSET
            report_cell = changelog_sheet.cell(row=current_row, column=report_col_idx)
            report_cell.value = str(report_cell.value)
            report_cell.data_type = 's'

    def generate_change_report(self, delta, file_path, change_report_linkback_url):
        self.add_summary_sheet_info(change_report_linkback_url, delta)
        for changeset in delta:
            if changeset["action"] != "changed":
                continue
            changelog_sheet = self.change_report.copy_worksheet(self.change_report["template"])
            changelog_sheet.title = changeset["target"]
            self.change_report_row_idx = TEMPLATE_ROW_OFFSET
            context_by_rows = self.map_nodes_by_rows(changeset, node_type="context")
            changes_by_rows = self.map_nodes_by_rows(changeset, node_type="changes")

            template_for_right_post_headers = changelog_sheet.cell(2, 5)
            template_for_col_letters = changelog_sheet.cell(2, 1)
            self.add_sheet_column_headers(changeset, changelog_sheet, template_for_right_post_headers, template_for_col_letters)
            changelog_sheet.freeze_panes = "E3"  # Makes the headers sticky for better visibility on large change reports
            processed_rows = []

            # NB we're relying on the sort order of the row_changes dict. Which isn't great, but whatever.
            if "deleted" in changeset["row_changes"]:
                for row_change in changeset["row_changes"]["deleted"].values():
                    self.add_delete_to_changelog(changelog_sheet, row_change)
                    self.style_excel_prev_and_curr_idx_cols(changelog_sheet, self.change_report_row_idx)
            if "inserted" in changeset["row_changes"]:
                for row_change in changeset["row_changes"]["inserted"].values():
                    self.add_insert_to_changelog(changelog_sheet, changeset, row_change)
                    processed_rows.append(row_change["curr_idx"])
                    self.style_excel_prev_and_curr_idx_cols(changelog_sheet, self.change_report_row_idx)
            if "moved" in changeset["row_changes"]:
                for row_change in changeset["row_changes"]["moved"].values():
                    self.add_moved_to_changelog(changelog_sheet, changes_by_rows, context_by_rows, row_change)
                    processed_rows.append(row_change["curr_idx"])
                    self.style_excel_prev_and_curr_idx_cols(changelog_sheet, self.change_report_row_idx)

            new_row_contents = {}  # key will be row number

            # Rows with Cell changes
            cell_changes = [ch for ch in changeset["changes"].values() if ch["key"] not in processed_rows]
            for idx, raw_change in enumerate(cell_changes):
                change = CellChange.from_dict(raw_change)
                if change.key not in new_row_contents:
                    new_row_contents[change.key] = {}
                new_row_contents[change.key][change.labels[0]] = raw_change

            for row_idx in new_row_contents.keys():
                self.add_rows_with_cell_changes_to_changelog(changelog_sheet, changeset, row_idx)

        if len(self.change_report.sheetnames) == 1:
            default_sheet = self.change_report["template"]
            default_sheet.title = "No changes detected"
        else:
            del self.change_report["template"]

        CleanCopy.remove_metadata(self.change_report, change_report=True)
        self.change_report.save(file_path)
