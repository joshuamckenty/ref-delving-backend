from nis import match

import pytest
from datasketch import MinHashLSH
from engine.deleted_rows import (collapsed_deleted_rows_under_right_idx,
                                 find_top_and_bottom_pair,
                                 imaginary_right_idx_for_deleted_row)
from engine.delvewb import DelveWorkbook
from engine.lsh import (LSH_SENSITIVITY_THRESHOLD, min_hash, shingle_cell,
                        shingle_row, shingle_string)
from engine.test.make_mocked_opxl import (make_mocked_opxl_cell,
                                          make_mocked_opxl_rows,
                                          mocked_opxl_row)
from engine.translator import Translator
from openpyxl.cell.cell import (TYPE_BOOL, TYPE_ERROR, TYPE_FORMULA,
                                TYPE_INLINE, TYPE_NULL, TYPE_NUMERIC,
                                TYPE_STRING)

from make_mocked_opxl import make_mocked_opxl_rows


def test_moves_with_no_deletes_case(simple_row_a, simple_row_b):
    delta = simple_row_a.calculate_delta(simple_row_b)
    assert len(delta[0]["changes"]) == 1
    assert len(delta[0]["row_changes"]) == 1


def test_detect_row_insert(add_row_a, add_row_a_b1):
    delta = add_row_a.calculate_delta(add_row_a_b1)

    assert len(delta[0]["changes"]) == 4  # only show non-empty columns.
    assert len(delta[0]["row_changes"]["inserted"]) == 1

    added_row_dict = delta[0]["row_changes"]["inserted"]["row://3"]
    assert added_row_dict["action"] == "inserted"
    assert added_row_dict["prev_idx"] == None
    assert added_row_dict["curr_idx"] == 3
    for cell in delta[0]["changes"].values():
        assert cell["impacted_by"] == ["row_changes/inserted/3"]


def test_detect_row_delete(add_row_a, add_row_a_b1):
    delta = add_row_a_b1.calculate_delta(add_row_a)
    assert len(delta[0]["changes"]) == 0
    assert len(delta[0]["row_changes"]["deleted"]) == 1
    deleted_row_dict = delta[0]["row_changes"]["deleted"]["row://3"]
    assert deleted_row_dict["action"] == "deleted"
    assert deleted_row_dict["prev_idx"] == 3
    assert deleted_row_dict["curr_idx"] == None
    assert len(deleted_row_dict["cells"]) == 10
    assert deleted_row_dict["cells"]["cell://A3"]["old_value"] == 'This%20row'
    for cell in delta[0]["changes"].values():
        assert cell["impacted_by"] == ["row_changes/deleted/3"]


def test_detect_row_delete_and_add_together(move_row_a, move_row_b1):
    delta = move_row_a.calculate_delta(move_row_b1)
    assert len(delta[0]["changes"]) == 6

    assert len(delta[0]["row_changes"]["deleted"]) == 1
    deleted_row_dict = delta[0]["row_changes"]["deleted"]["row://2"]
    assert deleted_row_dict["action"] == "deleted"
    assert deleted_row_dict["prev_idx"] == 2
    assert deleted_row_dict["curr_idx"] == None
    assert len(deleted_row_dict["cells"]) == 6
    assert deleted_row_dict["cells"]["cell://A2"]["old_value"] == 'This%20'

    assert len(delta[0]["row_changes"]["inserted"]) == 1
    added_row_dict = delta[0]["row_changes"]["inserted"]["row://3"]
    assert added_row_dict["action"] == "inserted"
    assert added_row_dict["prev_idx"] == None
    assert added_row_dict["curr_idx"] == 3


def test_complex_row_move(complex_row_moves_a, complex_row_moves_b1):
    delta = complex_row_moves_a.calculate_delta(complex_row_moves_b1)
    assert len(delta[0]["row_changes"]["inserted"]) == 2
    assert len(delta[0]["row_changes"]["deleted"]) == 1
    assert len(delta[0]["row_changes"]["moved"]) == 1

    # change in non-moved row:
    assert "cell://D7" in delta[0]["changes"]
    # change in implicity moved row:
    assert "cell://F10" in delta[0]["changes"]
    # changes for the inserted row with data
    assert "cell://A8" in delta[0]["changes"]
    # no changes for the inserted row w/o data
    assert "cell://A6" not in delta[0]["changes"]
    # change in the moved row
    assert "cell://H4" in delta[0]["changes"]


def test_detect_row_swap(swap_row_a, swap_row_a_b1):
    delta = swap_row_a.calculate_delta(swap_row_a_b1)
    assert len(delta[0]["row_changes"]["moved"]) == 2


def test_duplicate_rows_moving(duplicate_rows_1, duplicate_rows_2):
    delta = duplicate_rows_1.calculate_delta(duplicate_rows_2)
    assert len(delta[0]["row_changes"]) == 2


def test_detect_row_swap(swap_row_a, swap_row_a_b1):
    assert swap_row_a.hashes("Sheet1").get(
        3) == swap_row_a_b1.hashes("Sheet1").get(7)
    assert swap_row_a.hashes("Sheet1").get(
        7) == swap_row_a_b1.hashes("Sheet1").get(3)

    delta = swap_row_a.calculate_delta(swap_row_a_b1)

    assert delta[0]["row_changes"]["moved"]["row://3"]["action"] == "moved"
    assert delta[0]["row_changes"]["moved"]["row://3"]["curr_idx"] == 3
    assert delta[0]["row_changes"]["moved"]["row://3"]["prev_idx"] == 7

    assert delta[0]["row_changes"]["moved"]["row://7"]["action"] == "moved"
    assert delta[0]["row_changes"]["moved"]["row://7"]["curr_idx"] == 7
    assert delta[0]["row_changes"]["moved"]["row://7"]["prev_idx"] == 3


class TestRowMove:
    def test_detects_new_position_of_row(self, move_row_simple_a, move_row_simple_b, move_row_simple_c):
        delta_with_simple_move = move_row_simple_a.calculate_delta(
            move_row_simple_b)
        changes = delta_with_simple_move[0]["row_changes"]
        assert changes["inserted"]["row://1"]["action"] == "inserted"
        assert len(changes) == 1

        delta_with_new_row = move_row_simple_b.calculate_delta(
            move_row_simple_c)
        changes = delta_with_new_row[0]
        assert len(changes["changes"]) == 6
        assert changes["row_changes"]["deleted"]["row://1"]["action"] == "deleted"
        assert changes["changes"]["cell://C2"]["action"] == "added"
        assert changes["changes"]["cell://C2"]["new_value"] == "new"
        assert changes["changes"]["cell://C2"]["old_value"] is None

        delta_with_squashed_row = move_row_simple_c.calculate_delta(
            move_row_simple_b)
        changes = delta_with_squashed_row[0]["row_changes"]
        assert len(changes) == 2
        assert changes["deleted"]["row://2"]["action"] == "deleted"
        assert changes["inserted"]["row://1"]["action"] == "inserted"

    def test_row_move_with_shrinking_spreadsheet(self, move_row_shrink_sheet_a, move_row_shrink_sheet_b):
        delta_with_fewer_rows_after_move = move_row_shrink_sheet_a.calculate_delta(
            move_row_shrink_sheet_b)
        changes = delta_with_fewer_rows_after_move[0]["row_changes"]
        assert len(changes) == 1
        assert changes["deleted"]["row://1"]["action"] == "deleted"


class TestRawDeltaOfRow:

    def test_merged_cell_moved(self, merge_cell_a, merge_cell_a_b1):
        delta = merge_cell_a.calculate_delta(merge_cell_a_b1)
        assert delta[0]["row_changes"]["inserted"]["row://2"]["action"] == "inserted"

    def test_row_deleted(self, delete_row_a, delete_row_a_b1):
        assert delete_row_a.hashes("Sheet1").get(
            3) != delete_row_a.hashes("Sheet1").get(2)
        assert delete_row_a.hashes("Sheet1").get(
            3) == delete_row_a_b1.hashes("Sheet1").get(2)
        delta = delete_row_a.calculate_delta(delete_row_a_b1)
        assert delta[0]["row_changes"]["deleted"]["row://2"]["action"] == "deleted"

    def test_row_added(self, add_row_a, add_row_a_b1):
        assert add_row_a.hashes("Sheet1").get(
            2) == add_row_a_b1.hashes("Sheet1").get(2)
        assert add_row_a.hashes("Sheet1").get(
            3) != add_row_a_b1.hashes("Sheet1").get(3)

        delta = add_row_a.calculate_delta(add_row_a_b1)
        assert delta[0]["row_changes"]["inserted"]["row://3"]["action"] == "inserted"


class TestRowDeletions:

    def test_find_top_and_bottom_pair(self):
        deleted_row = 5
        matched_row_pairs = [(1, 11), (2, 12), (3, 13), (4, 14), (6, 15), (7, 16), (8, 17), (9, 18), (10, 19)]

        assert find_top_and_bottom_pair([deleted_row], matched_row_pairs) == {5: {'top': (4, 14), 'bottom': (6, 15)}}

        deleted_rows = [5, 6, 7]
        matched_row_pairs = [(1, 11), (2, 12), (3, 13), (4, 14), (8, 15), (9, 16), (10, 17)]

        assert find_top_and_bottom_pair(deleted_rows, matched_row_pairs) == {
            5: {'top': (4, 14), 'bottom': (8, 15)},
            6: {'top': (4, 14), 'bottom': (8, 15)},
            7: {'top': (4, 14), 'bottom': (8, 15)}}

    def test_collapsed_deleted_rows_no_deleted_rows(self):
        deleted_rows = set()
        matched_row_pairs = [(1, 1), (2, 2)]
        assert collapsed_deleted_rows_under_right_idx(deleted_rows, matched_row_pairs) == {}
        deleted_rows = None
        assert collapsed_deleted_rows_under_right_idx(deleted_rows, matched_row_pairs) == {}

    def test_find_display_idx_for_deleted_rows(self):
        # no matched rows case
        deleted_row = 2
        matched_row_pairs = []
        assert collapsed_deleted_rows_under_right_idx([deleted_row], matched_row_pairs) == {1: [deleted_row]}
        assert imaginary_right_idx_for_deleted_row(deleted_row, matched_row_pairs) == 2

    def test_more_finding_display_idx_tests(self):
        # simple middle of range case
        deleted_row = 2
        matched_row_pairs = [(1, 1), (3, 2)]
        assert collapsed_deleted_rows_under_right_idx([deleted_row], matched_row_pairs) == {1: [deleted_row]}
        assert imaginary_right_idx_for_deleted_row(deleted_row, matched_row_pairs) == -1

        # follow top row
        deleted_row = 2
        matched_row_pairs = [(1, 1), (3, 8)]
        assert collapsed_deleted_rows_under_right_idx([deleted_row], matched_row_pairs) == {1: [deleted_row]}
        assert imaginary_right_idx_for_deleted_row(deleted_row, matched_row_pairs) == 2

        # follow bottom row
        deleted_row = 3
        matched_row_pairs = [(2, 10), (4, 3)]
        assert collapsed_deleted_rows_under_right_idx([deleted_row], matched_row_pairs) == {2: [deleted_row]}
        assert imaginary_right_idx_for_deleted_row(deleted_row, matched_row_pairs) == 2

        # follow bottom row with range
        deleted_rows = [2, 3]
        matched_row_pairs = [(1, 10), (4, 3)]
        assert collapsed_deleted_rows_under_right_idx(deleted_rows, matched_row_pairs) == {2: deleted_rows}
        assert imaginary_right_idx_for_deleted_row(2, matched_row_pairs) == 1

    def test_delete_with_moved_away_range(self):    # delete with moved away range
        deleted_row = 3
        matched_row_pairs = [(1, 11), (2, 12), (4, 13), (5, 14)]
        assert collapsed_deleted_rows_under_right_idx([deleted_row], matched_row_pairs) == {12: [deleted_row]}
        assert imaginary_right_idx_for_deleted_row(deleted_row, matched_row_pairs) == -1

    def test_more_delete_cases(self):
        # range of deleted rows
        deleted_rows = [5, 6, 7]
        matched_row_pairs = [(1, 11), (2, 12), (3, 13), (4, 14), (8, 15), (9, 16), (10, 17)]
        assert collapsed_deleted_rows_under_right_idx(deleted_rows, matched_row_pairs) == {
            14: deleted_rows}
        assert imaginary_right_idx_for_deleted_row(5, matched_row_pairs) == -1
        assert imaginary_right_idx_for_deleted_row(6, matched_row_pairs) == -1
        assert imaginary_right_idx_for_deleted_row(7, matched_row_pairs) == -1

        # range of deleted rows following bottom
        deleted_rows = [5, 6, 7]
        matched_row_pairs = [(1, 11), (2, 12), (3, 13), (4, 14), (8, 5), (9, 6), (10, 7)]
        assert collapsed_deleted_rows_under_right_idx(deleted_rows, matched_row_pairs) == {
            4: deleted_rows}
        assert imaginary_right_idx_for_deleted_row(5, matched_row_pairs) == 2
        assert imaginary_right_idx_for_deleted_row(6, matched_row_pairs) == 3
        assert imaginary_right_idx_for_deleted_row(7, matched_row_pairs) == 4

        # range crossing 0
        deleted_rows = [2, 3, 4]
        matched_row_pairs = [(1, 11), (5, 2), (6, 3)]
        assert collapsed_deleted_rows_under_right_idx(deleted_rows, matched_row_pairs) == {
            1: deleted_rows}
        assert imaginary_right_idx_for_deleted_row(2, matched_row_pairs) == -1
        assert imaginary_right_idx_for_deleted_row(3, matched_row_pairs) == 0
        assert imaginary_right_idx_for_deleted_row(4, matched_row_pairs) == 1

        # zero index case
        deleted_row = 1
        matched_row_pairs = [(2, 1), (3, 2), (4, 3), (5, 4)]
        assert collapsed_deleted_rows_under_right_idx([deleted_row], matched_row_pairs) == {0: [deleted_row]}
        assert imaginary_right_idx_for_deleted_row(deleted_row, matched_row_pairs) == 0  # there is no insert this could match

    def test_out_of_range_delete_case(self):
        # out of range case
        deleted_row = 40
        matched_row_pairs = [(1, 1), (2, 2), (3, 3), (4, 4)]
        assert collapsed_deleted_rows_under_right_idx([deleted_row], matched_row_pairs) == {39: [deleted_row]}
        assert imaginary_right_idx_for_deleted_row(deleted_row, matched_row_pairs) == 40

    def test_even_more_cases(self):
        # out of range case
        deleted_row = 2
        matched_row_pairs = [(10, 10), (11, 11), (12, 12), (13, 13)]
        assert collapsed_deleted_rows_under_right_idx([deleted_row], matched_row_pairs) == {1: [deleted_row]}
        assert imaginary_right_idx_for_deleted_row(deleted_row, matched_row_pairs) == 2

        # error case
        deleted_rows = [1]
        matched_row_pairs = [(1, 1), (3, 2), (4, 3), (5, 4)]
        # throws error if index is in matched_row_pairs
        with pytest.raises(Exception):
            collapsed_deleted_rows_under_right_idx(deleted_rows, matched_row_pairs)

    def test_case_caught_in_the_wild(self):
        deleted_rows = [9, 10]
        matched_row_pairs = [(8, 2), (11, 4)]
        # CCM I want to look at this with Brandon
        # assert collapsed_deleted_rows_under_right_idx(deleted_rows, matched_row_pairs) == {2: deleted_rows}
        assert imaginary_right_idx_for_deleted_row(10, matched_row_pairs) == 3
        assert imaginary_right_idx_for_deleted_row(9, matched_row_pairs) == 3

    def test_multiple_delete_ranges_show_up_under_the_same_index(self):
        deleted_rows = [73, 75, 76]
        matched_row_pairs = [(72, 75), (74, 78), (77, 76)]
        assert collapsed_deleted_rows_under_right_idx(deleted_rows, matched_row_pairs) == {75: deleted_rows}

    def test_deleted_row_includes_display_after_idx(self, deleted_moves_with_row_left, deleted_moves_with_row_right):
        delta = deleted_moves_with_row_left.calculate_delta(deleted_moves_with_row_right, only_sheet='deleted_row_in_moves')
        assert delta[0]["row_changes"]["deleted"]["row://5"]["action"] == "deleted"
        assert delta[0]["row_changes"]["deleted"]["row://5"]["display_after_idx"] == 14

    def test_deleted_row_ranges_includes_display_after_idxs(self, deleted_moves_with_row_left, deleted_moves_with_row_right):
        delta = deleted_moves_with_row_left.calculate_delta(deleted_moves_with_row_right, only_sheet='deleted_rows_interleaved_groups')
        assert "row://7" in delta[0]["row_changes"]["moved"]
        assert "row://8" in delta[0]["row_changes"]["moved"]
        assert len(delta[0]["row_changes"]["deleted"]) == 1
        assert "row://9" in delta[0]["row_changes"]["deleted"]
        # rows that are 'cleared' are shown as a change.
        assert "cell://A1" in delta[0]["changes"]
        assert "cell://A2" in delta[0]["changes"]
        assert delta[0]["row_changes"]["deleted"]["row://9"]["display_after_idx"] == 8

    def test_putting_values_in_empty_row_is_a_change(self, deleted_moves_with_row_right, deleted_moves_with_row_left):
        delta = deleted_moves_with_row_right.calculate_delta(deleted_moves_with_row_left, only_sheet='deleted_rows_interleaved_groups')
        assert "row://1" in delta[0]["row_changes"]["moved"]
        assert "row://2" in delta[0]["row_changes"]["moved"]
        assert len(delta[0]["row_changes"]["inserted"]) == 1
        assert "row://9" in delta[0]["row_changes"]["inserted"]
        # rows that are 'cleared' are shown as a change.
        assert "cell://A3" in delta[0]["changes"]
        assert "cell://A4" in delta[0]["changes"]

    def test_deleted_rows_with_matching_indexes(self):
        #        deleted_rows = [2, 3, 4, 5]
        matched_row_pairs = [(3, 7), (8, 4)]
        assert imaginary_right_idx_for_deleted_row(1, matched_row_pairs) == 5
        assert imaginary_right_idx_for_deleted_row(2, matched_row_pairs) == 6
        assert imaginary_right_idx_for_deleted_row(9, matched_row_pairs) == 5
        assert imaginary_right_idx_for_deleted_row(10, matched_row_pairs) == 6

    def test_if_multiple_deleted_rows_go_to_same_index_pick_the_best(self, multiple_deletes_match_insert_a, multiple_deletes_match_insert_b):
        delta = multiple_deletes_match_insert_a.calculate_delta(multiple_deletes_match_insert_b)
        assert len(delta[0]["row_changes"]) == 2
        assert len(delta[0]["row_changes"]["deleted"]) == 4
        assert len(delta[0]["row_changes"]["inserted"]) == 1
        assert "row://3" in delta[0]["row_changes"]["deleted"]
        assert delta[0]["row_changes"]["deleted"]["row://3"]["display_after_idx"] == 2
        assert "row://7" in delta[0]["row_changes"]["deleted"]
        assert delta[0]["row_changes"]["deleted"]["row://7"]["display_after_idx"] == 5
        assert "row://12" in delta[0]["row_changes"]["deleted"]
        assert "row://13" in delta[0]["row_changes"]["deleted"]
        assert delta[0]["row_changes"]["deleted"]["row://12"]["display_after_idx"] == 9
        assert delta[0]["row_changes"]["deleted"]["row://13"]["display_after_idx"] == 9
        assert "row://10" in delta[0]["row_changes"]["inserted"]

    def test_match_deleted_row_with_empty_row_shows_up_as_cleared(self, cleared_row_a, cleared_row_b):
        delta = cleared_row_a.calculate_delta(cleared_row_b)
        assert len(delta[0]["row_changes"]) == 0
        assert "cell://A2" in delta[0]["changes"]
        assert delta[0]["changes"]["cell://A2"]["action"] == "deleted"

    def test_match_empty_row_with_new_data_shows_up_as_new_values(self, cleared_row_b, cleared_row_a):
        delta = cleared_row_b.calculate_delta(cleared_row_a)
        assert len(delta[0]["row_changes"]) == 0
        assert "cell://A2" in delta[0]["changes"]
        assert delta[0]["changes"]["cell://A2"]["action"] == "added"


class TestFormulaHeavyRows:

    # integration test
    def test_matching_total_formula_rows(self, sheet_with_total_row_a, sheet_with_total_row_b):
        delta = sheet_with_total_row_a.calculate_delta(sheet_with_total_row_b)
        assert "row://14" not in delta[0]["row_changes"]["inserted"]
        assert len(delta[0]["row_changes"]) == 1
        assert len(delta[0]["row_changes"]["inserted"]) == 5

    def test_total_style_row_matching(self):
        right_row_values = ["Total", "", "", "=SUM(D2:D7)", "=SUM(E2:E7)", "=SUM(F2:F7)", "=SUM(G2:G7)", "=SUM(H2:H7)"]
        left_row_values = ["Total", "", "", "=SUM(D2:D9)", "=SUM(E2:E9)", "=SUM(F2:F9)", "=SUM(G2:G9)", "=SUM(H2:H9)"]

        right_row = mocked_opxl_row(right_row_values)
        left_row = mocked_opxl_row(left_row_values)

        right_tokens = shingle_row(right_row)
        left_tokens = shingle_row(left_row)

        exact_jaccard = float(len(right_tokens.intersection(left_tokens))) / float(len(right_tokens.union(left_tokens)))
        assert exact_jaccard > LSH_SENSITIVITY_THRESHOLD

        right_min_hash = min_hash(right_row)
        left_min_hash = min_hash(left_row)
        estimated_jaccard = right_min_hash.jaccard(left_min_hash)
        assert estimated_jaccard > LSH_SENSITIVITY_THRESHOLD

    def test_jaccard_with_formula_column(self):
        # These rows relate to the formula_similarity_v fixtures, where the left row 3 is paired with the right row 6 as a row move.
        # Note that in this case, the jaccard similarity is lower than our lsh threshold.
        left_row_values = [[3, "some", "=EXP(A3)"]]
        right_row_values = [[7, "stuff", "=EXP(A7)"]]

        # Start rows chosen so that the tokens match what is seen in delta.py
        left_row = make_mocked_opxl_rows(left_row_values, start_row=3)[0]
        right_row = make_mocked_opxl_rows(right_row_values, start_row=7)[0]

        right_tokens = shingle_row(right_row)
        left_tokens = shingle_row(left_row)

        exact_jaccard = float(len(right_tokens.intersection(left_tokens))) / float(len(right_tokens.union(left_tokens)))
        assert exact_jaccard < LSH_SENSITIVITY_THRESHOLD

        left_min_hash = min_hash(left_row)
        right_min_hash = min_hash(right_row)

        estimated_jaccard = right_min_hash.jaccard(left_min_hash)
        assert estimated_jaccard < LSH_SENSITIVITY_THRESHOLD
