import itertools
import json
from enum import Enum

from datasketch import MinHashLSH
from openpyxl.cell.read_only import EmptyCell
from openpyxl.utils.cell import (column_index_from_string,
                                 coordinate_from_string, get_column_letter)

from engine.cell_change import (CELL_CHANGE_TYPE, CELL_TYPE, CellChange,
                                is_different, quote_not_none)
from engine.deleted_rows import (collapsed_deleted_rows_under_right_idx,
                                 display_index_for_deleted_row,
                                 imaginary_right_idx_for_deleted_row)
from engine.literals import DELVING_METADATA_SHEET, EMPTY_ROW_HASH_PREFIX
from engine.lsh import LSH_NUM_PERMUTATIONS, LSH_SENSITIVITY_THRESHOLD
from engine.utils import (adjacent_cells, cell_is_empty,
                          compute_collateral_moves, copy_sheet,
                          excel_alphabet_sort_keys, excel_sort_row_keys)

IDENTICAL_ROW = "identical"
CHANGED_ROW = "changed"


class ROW_CHANGE_TYPE(Enum):
    MOVED = "moved"
    INSERTED = "inserted"
    DELETED = "deleted"


def sorted_columns(col_set):
    indexes = set()
    sorted_list = []
    for col_letter in col_set:
        indexes.add(column_index_from_string(col_letter))
    sorted_indexes = sorted(indexes)
    for index in sorted_indexes:
        sorted_list.append(get_column_letter(index))
    return sorted_list


class ChangesetSummary:

    def __init__(self):
        self.changed_rows = set()
        self.changed_cols = set()
        self.context_rows = set()
        self.context_cols = set()
        self.row_change_counts = {}
        self.cell_change_counts = {}
        self.max_rows = 0  # FIXME: remove after adding 'last_data_row' in post sheet metatdata
        for row_change_type in ROW_CHANGE_TYPE:
            self.row_change_counts[row_change_type.value] = 0

        for cell_type in CELL_TYPE:
            self.cell_change_counts[cell_type.value] = {}
            for cell_change_type in CELL_CHANGE_TYPE:
                self.cell_change_counts[cell_type.value][cell_change_type.value] = 0

    def incr_cell_change_count(self, cell_type, change_type, col, row_idx):
        self.changed_rows.add(row_idx)
        self.changed_cols.add(col)
        self.cell_change_counts[cell_type.value][change_type.value] += 1

    def incr_row_change_count(self, change_type, row_idx, row):
        self.changed_rows.add(row_idx)
        self.row_change_counts[change_type.value] += 1
        for cell in row:
            if not cell_is_empty(cell):
                (col, row) = coordinate_from_string(cell.coordinate)
                self.changed_cols.add(col)

    def incr_context_count(self, coord):
        (col, row) = coordinate_from_string(coord)
        self.context_cols.add(col)
        self.context_rows.add(row)

    def summary_dict(self):
        return {"changed_rows": sorted(self.changed_rows),
                "changed_cols": sorted_columns(self.changed_cols),
                "context_rows": sorted(self.context_rows),
                "context_cols": sorted_columns(self.context_cols),
                "all_rows": sorted(self.changed_rows.union(self.context_rows)),
                "all_cols": sorted_columns(self.changed_cols.union(self.context_cols)),
                "cell_changes": self.cell_change_counts,
                "row_changes": self.row_change_counts,
                "max_rows": self.max_rows  # FIXME: remove after adding 'last_data_row' in post sheet metatdata
                }


class Delta:

    def __init__(self, delta_str=None):
        self.changesets = {}
        self._changeset_summarys = {}
        if delta_str:
            self.changesets = json.loads(delta_str)

    def __str__(self):
        return json.dumps(self.delta)

    def add_cell_change(self, sheet_name, change: CellChange):
        if sheet_name not in self.changesets:
            self.add_changeset(sheet_name)
        self.changesets[sheet_name]["changes"].update(change.dict())

    def add_changeset(self, sheet_name, details={}):
        self.sheet_order.append(sheet_name)
        self.changesets[sheet_name] = {
            'target': sheet_name,
            'changes': {},
            'context': {},
            "action": "changed",
            'prev_sheet_name': sheet_name,
            'curr_sheet_name': sheet_name,
            'row_changes': {}}
        self.changesets[sheet_name].update(details)
        self._changeset_summarys[sheet_name] = ChangesetSummary()

    def queue_context(self, sheet_name, cell_addr, col=None, row=None):
        (col, row) = coordinate_from_string(cell_addr)
        if row > self.right_wb.max_row(sheet_name):
            return
        max_col = self.right_wb.max_col(sheet_name)
        if max_col is not None and column_index_from_string(col) > max_col:
            return
        self._changeset_summarys[sheet_name].incr_context_count(cell_addr)
        self.changesets[sheet_name]['context'][f"cell://{cell_addr}"] = {"action": "context",
                                                                         "target": f"cell://{cell_addr}",
                                                                         "value": None,
                                                                         "key": row,
                                                                         "labels": col}

    def add_context(self, sheet_name, cell_addr, context_cell, col, row, context_type=None):
        self.changesets[sheet_name]['context'][f"cell://{cell_addr}"] = {
            "value": quote_not_none(context_cell.value),
            "action": context_type if context_type else "context",
            "target": f"cell://{cell_addr}",
            "key": row,
            "labels": col}

    def _add_sheet_context(self, sheet_name, action):
        sheet = None
        max_rows = None
        if action == "added":
            sheet = self.right_wb.wb[sheet_name]
            max_row = self.right_wb.max_row(sheet_name)
        else:
            sheet = self.left_wb.wb[sheet_name]
            max_row = self.left_wb.max_row(sheet_name)
        for row_idx, row in enumerate(sheet.rows, 1):
            if row_idx > max_row:
                break
            for col_idx, context_cell in enumerate(row, 1):
                col_letter = get_column_letter(col_idx)
                self.add_context(sheet_name, f"{col_letter}{row_idx}", context_cell, col_letter, row_idx)

    def calculate_delta(self, left_delvewb, right_delvewb, only_sheet=None):
        self.sheet_order = []
        self.changesets = {}
        self.left_wb = left_delvewb
        self.right_wb = right_delvewb
        self.raw_changeset_detection(only_sheet=only_sheet)
        self.add_cell_context()
        self._add_summarys_to_changesets()
        return list(self.changesets.values())

    def _add_summarys_to_changesets(self):
        for sheet_name in self._changeset_summarys.keys():
            self.changesets[sheet_name]["summary"] = self._changeset_summarys[sheet_name].summary_dict()
            # FIXME: remove after adding 'last_data_row' in post sheet metatdata
            match self.changesets[sheet_name]["action"]:
                case "deleted" | "renamed":
                    self.changesets[sheet_name]["summary"]["max_rows"] = self.left_wb.max_row(sheet_name)
                case "added" | "changed":
                    self.changesets[sheet_name]["summary"]["max_rows"] = self.right_wb.max_row(sheet_name)

    def apply_delta(self, target_wb, delta, source_wb=None, force=False):
        for changeset in delta:
            sheet_name = changeset["target"]
            if changeset["action"] == "added":
                if not source_wb:
                    raise Exception("Cannot add sheet without source_wb")
                if sheet_name not in source_wb.wb:
                    raise Exception(f'Source_wb missing sheet source for {sheet_name}')
                self._copy_wb_sheet(target_wb, sheet_name, source_wb)
                continue
            if changeset["action"] == "deleted":
                if sheet_name not in target_wb.wb:
                    continue
                target_wb.wb.remove_sheet(target_wb.wb[sheet_name])
                continue
            if sheet_name not in target_wb.wb:
                if not force:
                    raise Exception(f"Sheet {sheet_name} not found in target_wb")
                self._copy_wb_sheet(target_wb, sheet_name, source_wb)
            for change_address in changeset["changes"]:
                if "cell://" in change_address:
                    if changeset["changes"][change_address]["action"] == "context":
                        continue
                    change = CellChange.from_dict(changeset["changes"][change_address])

                    if target_wb.wb[sheet_name][change.coord].value != change.old_value and not force:
                        raise Exception(
                            "Can't apply conflicting delta without force")
                    if change.action.value == "deleted":
                        del target_wb.wb[sheet_name][change.coord]
                    else:
                        target_wb.wb[sheet_name][change.coord] = change.new_value
                    target_wb.mark_dirty()
                else:
                    raise Exception("Unknown change type")

    def _copy_wb_sheet(self, target_wb, sheet_name, source_wb):
        source_ws = source_wb.wb[sheet_name]
        target_ws = target_wb.wb.create_sheet(sheet_name)
        copy_sheet(source_ws, target_ws)

    def raw_changeset_detection(self, only_sheet=None, ignore_delving_metadata_sheet=True):
        right_sheets = self.right_wb.wb.sheetnames
        left_sheets = self.left_wb.wb.sheetnames
        processed_sheets = []

        if ignore_delving_metadata_sheet:
            if DELVING_METADATA_SHEET in right_sheets:
                right_sheets.remove(DELVING_METADATA_SHEET)
                print(f"Ignoring sheet from right: {DELVING_METADATA_SHEET}")
            if DELVING_METADATA_SHEET in left_sheets:
                left_sheets.remove(DELVING_METADATA_SHEET)
                print(f"Ignoring sheet from left: {DELVING_METADATA_SHEET}")

        if only_sheet:
            if only_sheet in right_sheets:
                right_sheets = [only_sheet]
            if only_sheet in left_sheets:
                left_sheets = [only_sheet]

        # Hack for the time being to create a changeset for workbooks that each have one sheet
        if (len(left_sheets) == 1 and len(right_sheets) == 1):
            print(f"Detecting changes on sheet {right_sheets[0]}")
            # PRAGMA: Dina wants this method to use both sheet names later on.
            right_sheet_name = right_sheets[0]
            left_sheet_name = left_sheets[0]
            if (left_sheet_name != right_sheet_name):
                self.add_changeset(right_sheet_name, {"action": "changed", "prev_sheet_name": left_sheet_name})
                self.add_changeset(left_sheet_name, {"action": "renamed", "curr_sheet_name": right_sheet_name})
            self.process_sheet_pair(left_sheet_name=left_sheets[0], right_sheet_name=right_sheets[0])
            processed_sheets.append(left_sheet_name)
            processed_sheets.append(right_sheet_name)
            return

        # handle sheets that are in left and right
        for sheet_name in [n for n in left_sheets if n in right_sheets]:
            print(f"Detecting changes on sheet {sheet_name}")
            self.process_sheet_pair(sheet_name=sheet_name)
            processed_sheets.append(sheet_name)

        for right_sheet_name in [n for n in right_sheets if n not in processed_sheets]:
            for left_sheet_name in [m for m in left_sheets if m not in processed_sheets]:
                if self.left_wb.headers(left_sheet_name) == self.right_wb.headers(right_sheet_name):
                    self.add_changeset(right_sheet_name, {"action": "changed", "prev_sheet_name": left_sheet_name})
                    self.add_changeset(left_sheet_name, {"action": "renamed", "curr_sheet_name": right_sheet_name})
                    self.process_sheet_pair(left_sheet_name=left_sheet_name, right_sheet_name=right_sheet_name)
                    processed_sheets.append(left_sheet_name)
                    processed_sheets.append(right_sheet_name)

        # unprocessed sheets on the left side
        for sheet_name in [n for n in right_sheets if n not in processed_sheets]:
            self.add_changeset(sheet_name, {"action": "added", "prev_sheet_name": None})
            self._add_sheet_context(sheet_name, "added")

        for sheet_name in [n for n in left_sheets if n not in processed_sheets]:
            self.add_changeset(sheet_name, {"action": "deleted"})
            self._add_sheet_context(sheet_name, "deleted")

    def process_sheet_pair(self, sheet_name=None, left_sheet_name=None, right_sheet_name=None):
        # you can pass in either the sheet_name which will be used for both, or a left and right name
        if sheet_name is not None:
            left_sheet_name = sheet_name
            right_sheet_name = sheet_name
        # elif left_sheet_name is None or right_sheet_name is None:
        #    throw an error

        left_hashes = self.left_wb.hashes(left_sheet_name)
        right_hashes = self.right_wb.hashes(right_sheet_name)

        left_key_hashes = self.left_wb._key_hashes[left_sheet_name]
        right_key_hashes = self.right_wb._key_hashes[right_sheet_name]

        left_min_hashes = self.left_wb._min_hashes[left_sheet_name]
        right_min_hashes = self.right_wb._min_hashes[right_sheet_name]

        unpaired_right_rows = set(right_hashes.keys())
        unpaired_left_rows = set(left_hashes.keys())

        right_row_pairs = {}  # Right_row_idx:  # should be a list of tuples

        # find exact matches and pair them.
        for (left_idx, left_row_hash) in left_hashes.items():
            if left_row_hash in right_hashes.inverse:
                # exact match!
                right_idx = right_hashes.inverse[left_row_hash]
                right_row_pairs[right_idx] = (left_idx, IDENTICAL_ROW)
                unpaired_left_rows.remove(left_idx)
                unpaired_right_rows.remove(right_idx)

        candidate_pairs = []
        if self.right_wb.required_keys.get(right_sheet_name):
            for left_idx in unpaired_left_rows:
                left_key_hash = left_key_hashes.get(left_idx)
                if left_key_hash in right_key_hashes.inverse:
                    right_idx = right_key_hashes.inverse[left_key_hash]
                    left_min_hash = left_min_hashes.get(left_idx)
                    similarity = left_min_hash.jaccard(right_min_hashes[right_idx])
                    candidate_pairs.append((similarity, left_idx, right_idx))
        else:
            # build index of right side rows.
            lsh = MinHashLSH(threshold=LSH_SENSITIVITY_THRESHOLD, num_perm=LSH_NUM_PERMUTATIONS)
            for right_idx in unpaired_right_rows:
                right_min_hash = right_min_hashes.get(right_idx)
                if right_min_hash:
                    lsh.insert(right_idx, right_min_hash)

            # find approximate matches and pair them
            for left_idx in unpaired_left_rows:
                left_min_hash = left_min_hashes.get(left_idx)
                if not left_min_hash:
                    continue
                candidates = lsh.query(left_min_hash)
                for right_idx in candidates:
                    similarity = left_min_hash.jaccard(right_min_hashes[right_idx])
                    candidate_pairs.append((similarity, left_idx, right_idx))

        # Greedily find the best candidate pairs
        candidate_pairs.sort(key=lambda c: c[0], reverse=True)
        for (similarity, left_idx, right_idx) in candidate_pairs:
            if left_idx in unpaired_left_rows and right_idx in unpaired_right_rows:
                right_row_pairs[right_idx] = (left_idx, CHANGED_ROW)
                unpaired_left_rows.remove(left_idx)
                unpaired_right_rows.remove(right_idx)

        # Find Matching Inserts and Deletes
        move_pairs = [(left_row_data[0], right_idx) for right_idx, left_row_data in right_row_pairs.items()]
        candidate_pairs = []
        candidate_deletes = unpaired_left_rows.copy()
        for left_idx in candidate_deletes:
            right_idx = imaginary_right_idx_for_deleted_row(left_idx, move_pairs)
            if right_idx in unpaired_right_rows:
                # look for some jaccard similarity
                if left_idx in left_min_hashes and right_idx in right_min_hashes:
                    if self.right_wb.required_keys.get(right_sheet_name) and left_key_hashes.get(left_idx) != right_key_hashes.get(right_idx):
                        continue
                    similarity = left_min_hashes[left_idx].jaccard(right_min_hashes[right_idx])
                    if similarity > 0:
                        candidate_pairs.append((similarity, left_idx, right_idx))
                # row cleared (right_row is empty) or data added to empty row (left_row empty)
                if left_hashes[left_idx].startswith(EMPTY_ROW_HASH_PREFIX) or right_hashes[right_idx].startswith(EMPTY_ROW_HASH_PREFIX):
                    candidate_pairs.append((0.0, left_idx, right_idx))

        # Again Greedily find the best candidate pairs
        candidate_pairs.sort(key=lambda c: c[0], reverse=True)
        for (similarity, left_idx, right_idx) in candidate_pairs:
            if left_idx in unpaired_left_rows and right_idx in unpaired_right_rows:
                right_row_pairs[right_idx] = (left_idx, CHANGED_ROW)
                unpaired_left_rows.remove(left_idx)
                unpaired_right_rows.remove(right_idx)

        move_pairs = [(left_row_data[0], right_idx) for right_idx, left_row_data in right_row_pairs.items()]

        # If move_pairs is empty, it means that we have *no* matching rows between the two sheets.  Let's do cell by cell
        if len(move_pairs) == 0:
            for i in left_hashes.keys():
                if i in unpaired_left_rows and i in unpaired_right_rows:
                    right_row_pairs[i] = (i, CHANGED_ROW)
                    unpaired_left_rows.remove(i)
                    unpaired_right_rows.remove(i)

        move_pairs = [(left_row_data[0], right_idx) for right_idx, left_row_data in right_row_pairs.items()]

        # Deleted Rows
        if len(unpaired_left_rows) > 0:
            display_deleted_row_locations = collapsed_deleted_rows_under_right_idx(unpaired_left_rows, move_pairs)
            for left_idx, left_row in enumerate(self.left_wb.wb[left_sheet_name].iter_rows(), 1):
                if left_idx > self.left_wb.max_row(left_sheet_name):
                    break
                if left_idx in unpaired_left_rows:
                    display_after_right_idx = display_index_for_deleted_row(display_deleted_row_locations, left_idx)
                    self.add_changes_for_deleted_row(right_sheet_name, left_idx, left_row, display_after_right_idx)

        actual_moves, collateral_moves = compute_collateral_moves(move_pairs)

        # Added & Changed Rows
        def wb_row_gen(wb, sheet_name, starting_row_idx):
            return wb[sheet_name].iter_rows(min_row=starting_row_idx)

        last_left_index_from_gen = 0
        left_gen = None

        left_rows_dict = {}
        needed_left_idxs = [left_idx for (left_idx, _change) in right_row_pairs.values()]
        for left_row_idx, left_row in enumerate(self.left_wb.wb[left_sheet_name].iter_rows(), 1):
            # print(left_row_idx, end="...", flush=True)
            if left_row_idx in needed_left_idxs:
                left_rows_dict[left_row_idx] = left_row

        for right_idx, right_row in enumerate(self.right_wb.wb[right_sheet_name].iter_rows(), 1):
            # print(right_idx, end='...', flush=True)
            if right_idx > self.right_wb.max_row(right_sheet_name):
                break
            if right_idx in unpaired_right_rows:
                self.add_changes_for_inserted_row(right_sheet_name, right_idx, right_row)

            if right_idx in right_row_pairs.keys():
                (left_idx, change) = right_row_pairs[right_idx]
                if change == CHANGED_ROW:
                    left_row = left_rows_dict.get(left_idx)
                    self.process_row_by_cells(right_sheet_name, left_row, right_row, right_idx)
                if (left_idx, right_idx) in actual_moves:
                    self.add_changes_for_moved_row(right_sheet_name, right_idx, left_idx, right_row)

        self.sort_changeset_keys()

    def sort_changeset_keys(self):
        for _, changeset in self.changesets.items():
            changeset['changes'] = excel_alphabet_sort_keys(changeset['changes'], from_target_scheme=True)
            changeset['context'] = excel_alphabet_sort_keys(changeset['context'], from_target_scheme=True)
            if 'deleted' in changeset['row_changes']:
                for _, row in changeset['row_changes']['deleted'].items():
                    row['cells'] = excel_sort_row_keys(row['cells'], from_target_scheme=True)

    def process_row_by_cells(self, sheet_name, left_row, right_row, row_idx):
        for col_idx, (left_cell, right_cell) in enumerate(
                itertools.zip_longest(left_row or [], right_row or []), 1):
            self.process_cell(sheet_name, left_cell,
                              right_cell, row_idx, col_idx)

    def row_inserted_change(self, row_idx):
        return {f"row://{row_idx}": {
                "action": "inserted",
                "target": f"row://{row_idx}",
                "curr_idx": row_idx,
                "prev_idx": None,
                "key": row_idx,
                "labels": None,
                }}

    def row_move_change(self, row_idx, prev_idx, distance):
        return {f"row://{row_idx}": {
                "action": "moved",
                "target": f"row://{row_idx}",
                "curr_idx": row_idx,
                "prev_idx": prev_idx,
                "key": row_idx,
                "labels": None,
                "distance": distance,
                }}

    def _prep_row_changes(self, sheet_name, type):
        if sheet_name not in self.changesets:
            self.add_changeset(sheet_name)
        if "row_changes" not in self.changesets[sheet_name]:
            self.changesets[sheet_name]["row_changes"] = {}
        if type not in self.changesets[sheet_name]["row_changes"]:
            self.changesets[sheet_name]["row_changes"][type] = {}

    def add_changes_for_moved_row(self, sheet_name, right_idx, left_idx, right_row):
        self._prep_row_changes(sheet_name, "moved")

        moved_row_dict = self.row_move_change(right_idx, left_idx, right_idx - left_idx)
        self.changesets[sheet_name]["row_changes"]["moved"].update(moved_row_dict)
        self._changeset_summarys[sheet_name].incr_row_change_count(ROW_CHANGE_TYPE.MOVED, right_idx, right_row)

    def add_changes_for_deleted_row(self, sheet_name, left_row_idx, row, display_after_right_idx):
        self._prep_row_changes(sheet_name, "deleted")

        cells = {}
        for cell in row:
            if isinstance(cell, EmptyCell):  # We have a better method for finding empty cells. -ccm
                continue
            change = CellChange(self.right_wb, cell.coordinate, cell, None, impacted_by=[f'row_changes/deleted/{left_row_idx}'])
            cells.update(change.dict())
        display_index = display_after_right_idx
        if display_index < 1:
            display_index = 1  # hack to work around our current front end. -ccm sad. it never asks for row 0.

        self._changeset_summarys[sheet_name].incr_row_change_count(ROW_CHANGE_TYPE.DELETED, display_index, row)

        deleted_row_dict = {f"row://{left_row_idx}": {
            "action": "deleted",
            "target": f"row://{left_row_idx}",
            "curr_idx": None,
            "prev_idx": left_row_idx,
            "display_after_idx": display_after_right_idx,
            "key": left_row_idx,
            "labels": None,
            "cells": cells
        }}
        self.changesets[sheet_name]["row_changes"]["deleted"].update(deleted_row_dict)

    def add_changes_for_inserted_row(self, sheet_name, row_idx, row):
        self._prep_row_changes(sheet_name, "inserted")
        self._changeset_summarys[sheet_name].incr_row_change_count(ROW_CHANGE_TYPE.INSERTED, row_idx, row)

        inserted_row_dict = self.row_inserted_change(row_idx)
        self.changesets[sheet_name]["row_changes"]["inserted"].update(inserted_row_dict)

        for new_cell in row:
            if not cell_is_empty(new_cell):
                coord = new_cell.coordinate
                change = CellChange(self.right_wb, coord, None, new_cell, impacted_by=[f'row_changes/inserted/{row_idx}'])
                self.add_cell_change(sheet_name, change)

    def process_cell(self, sheet_name, left_cell, right_cell, row_idx, col_idx):
        if is_different(right_cell, left_cell):
            col = get_column_letter(col_idx)
            coord = f"{col}{row_idx}"
            change = CellChange(self.right_wb, coord, left_cell, right_cell)
            if sheet_name not in self.changesets:
                self.add_changeset(sheet_name)
            self._changeset_summarys[sheet_name].incr_cell_change_count(change.cell_type, change.action, col, row_idx)
            self.add_cell_change(sheet_name, change)

    def add_cell_context(self):
        for changeset in self.changesets.values():
            if changeset["action"] in ["added", "deleted"]:
                continue
            if not changeset["target"] in self.right_wb.wb.sheetnames:
                changeset.update({"context": {}})
                continue
            max_column = self.right_wb.wb[changeset["target"]].max_column or 1
            sheet = self.right_wb.wb[changeset["target"]]

            for change in changeset["changes"]:
                for (col_letter, current_row) in adjacent_cells(change[7:]):
                    cell_addr = f"{col_letter}{current_row}"
                    target = f"cell://{col_letter}{current_row}"
                    if target in changeset["changes"] or target in changeset["context"]:
                        continue
                    else:
                        self.queue_context(changeset["target"], cell_addr, col_letter, current_row)

            context_rows = set()
            if "inserted" in changeset["row_changes"]:
                for row in changeset["row_changes"]["inserted"].values():
                    context_rows.add(row["curr_idx"] - 1)
                    context_rows.add(row["curr_idx"])  # flesh out empty cells.
                    context_rows.add(row["curr_idx"] + 1)
            if "deleted" in changeset["row_changes"]:
                for row in changeset["row_changes"]["deleted"].values():
                    display_after_idx = row["display_after_idx"]
                    context_rows.add(display_after_idx)
                    context_rows.add(display_after_idx + 1)
            if "moved" in changeset["row_changes"]:
                for row in changeset["row_changes"]["moved"].values():
                    idx = row["curr_idx"]
                    context_rows.add(idx - 1)
                    context_rows.add(idx)
                    context_rows.add(idx + 1)
                    # add breadslices for 'moved from' when available here. -ccm PRAGMA breadcrumb for the future.
            self._queue_context_for_row_indexes(context_rows, changeset, max_column)

            for row_idx, row in enumerate(sheet.rows, 1):
                if row_idx > self.right_wb.max_row(changeset["target"]):
                    break
                for col_idx, cell in enumerate(row, 1):
                    col_letter = get_column_letter(col_idx)
                    target = f"cell://{col_letter}{row_idx}"
                    if target in changeset["context"]:
                        self.add_context(changeset["target"], F"{col_letter}{row_idx}", cell, col_letter, row_idx)
                    else:
                        self.add_context(changeset["target"], F"{col_letter}{row_idx}", cell, col_letter, row_idx, "sheet_context")

    def _queue_context_for_row_indexes(self, row_indexes, changeset, max_column):
        sheet_name = changeset["target"]
        context_cols = self._changeset_summarys[sheet_name].context_cols.copy()
        changed_cols = self._changeset_summarys[sheet_name].changed_cols.copy()
        add_context_cols = context_cols.union(changed_cols)

        for row_idx in row_indexes:
            if row_idx < 1:
                continue
            for col_idx in range(1, max_column + 1):
                col_letter = get_column_letter(col_idx)
                if col_letter not in add_context_cols and len(add_context_cols) > 0:
                    continue  # only add context where it will be visible.
                target = f"cell://{col_letter}{row_idx}"
                if target in changeset["changes"] or target in changeset["context"]:
                    continue
                self.queue_context(changeset["target"], f"{col_letter}{row_idx}", col_letter, row_idx)
