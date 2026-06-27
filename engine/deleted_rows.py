# Helper functions for managing deleted rows
from ast import Del
from itertools import groupby
from typing import Dict, List, Literal, Tuple


DeletedRangesByIndex = Dict[Literal['top', 'bottom'], Tuple[int, int]]


def imaginary_right_idx_for_deleted_row(deleted_left_index, moved_row_pairs):

    if not moved_row_pairs:
        return deleted_left_index

    top_row_move = None
    bottom_row_move = None
    for (l, r) in moved_row_pairs:
        if l < deleted_left_index:
            if top_row_move is None or l > top_row_move[0]:
                top_row_move = (l, r)
        if l > deleted_left_index:
            if bottom_row_move is None or l < bottom_row_move[0]:
                bottom_row_move = (l, r)

    top_move_distance = abs(top_row_move[0] - top_row_move[1]) if top_row_move else None
    bottom_move_distance = abs(bottom_row_move[0] - bottom_row_move[1]) if bottom_row_move else None

    if top_move_distance is None and bottom_move_distance is None:
        return deleted_left_index

    if bottom_move_distance is None:
        top_offset = (deleted_left_index - top_row_move[0])
        return top_row_move[1] + top_offset

    elif top_move_distance is None:
        bottom_offset = (bottom_row_move[0] - deleted_left_index)
        return bottom_row_move[1] - bottom_offset

    delete_gap = bottom_row_move[0] - top_row_move[0] - 1

    if top_row_move[1] == bottom_row_move[1] - 1:
        # no room between the top and bottom rows
        return -1

    estimate = -1
    if top_move_distance <= bottom_move_distance + delete_gap:
        # index off the top.
        top_offset = (deleted_left_index - top_row_move[0])
        estimate = top_row_move[1] + top_offset
        if bottom_row_move[1] > top_row_move[1] and estimate >= bottom_row_move[1]:
            return bottom_row_move[1] - 1
    else:
        # index off the bottom.
        bottom_offset = (bottom_row_move[0] - deleted_left_index)
        estimate = bottom_row_move[1] - bottom_offset
        if bottom_row_move[1] > top_row_move[1] and estimate <= top_row_move[1]:
            return top_row_move[1] + 1
    return estimate


def display_index_for_deleted_row(potential_deleted_row_locations, left_idx):
    return next((display_after_right_idx for display_after_right_idx,
                 del_rows in potential_deleted_row_locations.items() if left_idx in del_rows), None)


def find_top_and_bottom_pair(unpaired_left_rows: set, list_pairs: List[Tuple[int, int]]) -> Dict[int, DeletedRangesByIndex]:

    matched_left_rows = [l for l in unpaired_left_rows if l in [l for l, _ in list_pairs]]
    if matched_left_rows:
        raise Exception(f'Deleted rows {matched_left_rows} was found in matched row pairs')

    delete_ranges = get_consecutive_ranges(list(sorted(unpaired_left_rows)))

    del_remapping = {}

    for del_range in delete_ranges:

        top_bread_slice = next(((l, r) for l, r in list_pairs if l == del_range.start - 1), None)
        bottom_bread_slice = next(((l, r) for l, r in list_pairs if l == del_range.stop), None)

        for r in del_range:
            del_remapping[r] = {
                "top": top_bread_slice,
                "bottom": bottom_bread_slice
            }

    return del_remapping


def collapsed_deleted_rows_under_right_idx(deleted_left_rows: set, moved_row_pairs: List[Tuple[int, int]]) -> Tuple[int, int]:
    if deleted_left_rows is None or len(deleted_left_rows) == 0:
        return {}

    deleted_ranges_pairs = find_top_and_bottom_pair(deleted_left_rows, moved_row_pairs)

    delete_ranges = get_consecutive_ranges(list(sorted(deleted_ranges_pairs.keys())))

    deleted_ranges_to_display = {}

    for del_range in delete_ranges:
        display_after_index = display_deleted_row_after(deleted_ranges_pairs, del_range)
        if display_after_index in deleted_ranges_to_display.keys():
            for i in del_range:
                deleted_ranges_to_display[display_after_index].append(i)
        else:
            deleted_ranges_to_display[display_after_index] = [i for i in del_range]

    return deleted_ranges_to_display


def use_top_or_bottom_slice(deleted_ranges_pairs: DeletedRangesByIndex, del_range: range):
    range_length = del_range.stop - del_range.start

    left_top_bread_slice = del_range.start - 1
    left_bottom_bread_slice = del_range.stop

    if left_top_bread_slice == 0:
        right_top_bread_slice = 0
    else:
        right_top_bread_slice = deleted_ranges_pairs[del_range.start]["top"][1] if deleted_ranges_pairs[del_range.start]["top"] else None

    right_bottom_bread_slice = deleted_ranges_pairs[del_range.stop -
                                                    1]["bottom"][1] if deleted_ranges_pairs[del_range.stop - 1]["bottom"] else None

    top_diff = right_top_bread_slice - left_top_bread_slice if right_top_bread_slice else None
    bottom_diff = right_bottom_bread_slice - left_bottom_bread_slice + range_length if right_bottom_bread_slice else None

    if top_diff is not None and bottom_diff is not None:
        if abs(top_diff) <= abs(bottom_diff):
            return "top"
        else:
            return "bottom"
    elif top_diff:
        return "top"
    elif bottom_diff:
        return "bottom"
    return None


def display_deleted_row_after(deleted_ranges_pairs: DeletedRangesByIndex, del_range: range):
    left_top_bread_slice = del_range.start - 1
    left_bottom_bread_slice = del_range.stop

    # get the difference between desired and actual bread slices
    if left_top_bread_slice == 0:
        right_top_bread_slice = 0
    else:
        right_top_bread_slice = deleted_ranges_pairs[del_range.start]["top"][1] if deleted_ranges_pairs[del_range.start]["top"] else None
    right_bottom_bread_slice = deleted_ranges_pairs[del_range.stop -
                                                    1]["bottom"][1] if deleted_ranges_pairs[del_range.stop - 1]["bottom"] else None

    top_diff = right_top_bread_slice - left_top_bread_slice if right_top_bread_slice else None
    bottom_diff = right_bottom_bread_slice - left_bottom_bread_slice if right_bottom_bread_slice else None

    if top_diff is not None and bottom_diff is not None:
        display_after_idx = right_top_bread_slice if abs(top_diff) <= abs(bottom_diff) else right_bottom_bread_slice - 1
    elif top_diff is not None:
        display_after_idx = right_top_bread_slice
    elif bottom_diff is not None:
        display_after_idx = right_bottom_bread_slice - 1
    else:
        display_after_idx = del_range.start - 1
    return display_after_idx


def get_consecutive_ranges(numbers: List[int], stop_after_range=True) -> List[range]:
    # stop_after_range ensures the range that comes back is inclusive the found values.
    # this is useful because range.stop is always the last value found + 1,
    # which can be confusing to read, but correct. Disable it at your own risk.
    stop = 1 if stop_after_range else 0
    cons_ranges = []
    for _, g in groupby(enumerate(numbers), lambda k: k[0] - k[1]):
        start = next(g)[1]
        end = list(v for _, v in g) or [start]
        cons_ranges.append(range(start, end[-1] + stop))
    return cons_ranges
