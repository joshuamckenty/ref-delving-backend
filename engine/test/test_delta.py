from engine.delta import Delta
from engine.cell_change import is_formula
from engine.utils import compute_collateral_moves


def test_is_formula():
    formulas = [
        "=A1"
        "= A1"]
    not_formulas = [
        "A1",
        "",
        " ",
        " =A1",
        "'=A1"]
    for formula in formulas:
        assert is_formula(formula)
    for not_formula in not_formulas:
        assert not is_formula(not_formula)


def test_deleted_and_added_sheets(two_sheets_single_cell_a, two_sheets_single_cell_b):
    delta = two_sheets_single_cell_a.calculate_delta(two_sheets_single_cell_b)
    assert delta[0]["target"] == "Sheet b"
    assert delta[0]["action"] == "added"

    assert delta[1]["target"] == "Sheet a"
    assert delta[1]["action"] == "deleted"


def test_unmatched_sheets_with_matching_header_rows_are_matched(one_sheet_different_name_a, one_sheet_different_name_b):
    delta = one_sheet_different_name_a.calculate_delta(one_sheet_different_name_b)
    sheetb_changeset = delta[0]
    assert sheetb_changeset['target'] == "Sheetb"
    assert sheetb_changeset['action'] == 'changed'
    assert sheetb_changeset['changes']['cell://E2']["old_value"] == "simple"
    assert sheetb_changeset['changes']['cell://E2']["new_value"] == "complex"
    assert sheetb_changeset['prev_sheet_name'] == "Sheet1"
    sheet1_changeset = delta[1]  # having two changesets for the same sheet is hacky bs. -ccm
    assert sheet1_changeset['target'] == "Sheet1"
    assert sheet1_changeset['action'] == 'renamed'
    assert sheet1_changeset['curr_sheet_name'] == 'Sheetb'


def test_unmatched_sheets_with_non_matching_header_rows_are_not_matched(two_sheets_single_cell_a, two_sheets_single_cell_b):
    delta = two_sheets_single_cell_a.calculate_delta(two_sheets_single_cell_b)
    assert len(delta) == 2

    sheet_b_changes = delta[0]
    assert sheet_b_changes['target'] == "Sheet b"
    assert sheet_b_changes['action'] == "added"

    sheet_1_changes = delta[1]
    assert sheet_1_changes['target'] == "Sheet a"
    assert sheet_1_changes['action'] == 'deleted'


def test_only_sheet_identifies_added_sheets(review_multisheet_a, review_multisheet_b2):
    delta = Delta()
    delta.calculate_delta(review_multisheet_a, review_multisheet_b2, only_sheet="Other Stuff")
    deleted_sheet_changeset = delta.changesets["Other Stuff"]
    assert deleted_sheet_changeset["action"] == 'deleted'


def test_sheet_changes_include_cell_changes_as_context(review_multisheet_a, review_multisheet_b1, review_multisheet_b2):
    first_delta = Delta()
    first_delta.calculate_delta(review_multisheet_a, review_multisheet_b1)

    first_added_sheet_changeset = first_delta.changesets["Sheet will be deleted"]
    assert len(first_added_sheet_changeset["changes"]) == 0

    delta = Delta()
    delta.calculate_delta(review_multisheet_a, review_multisheet_b2)

    added_sheet_changeset = delta.changesets["Renamed Other Stuff"]
    assert added_sheet_changeset["action"] == "added"

    assert len(added_sheet_changeset["changes"]) == 0
    assert len(added_sheet_changeset["context"]) == 15

    assert added_sheet_changeset["context"]['cell://B3']['value'].replace("%20", " ") == 'This is my base'

    deleted_sheet_changeset = delta.changesets["Other Stuff"]
    assert deleted_sheet_changeset["action"] == 'deleted'

    assert len(deleted_sheet_changeset["changes"]) == 0
    assert len(added_sheet_changeset["context"]) == 15
    assert deleted_sheet_changeset["context"]['cell://B3']['action'] == 'context'
    assert deleted_sheet_changeset["context"]['cell://B3']['value'].replace("%20", " ") == 'This is my base'


def test_lis_returns_collateral_moves():
    row_pairs = [(1, 1), (3, 4), (4, 2), (5, 3), (6, 5), (7, 7), (8, 9), (9, 10)]
    moves, collateral = compute_collateral_moves(row_pairs)
    assert collateral == [(1, 1), (4, 2), (5, 3), (6, 5), (7, 7), (8, 9), (9, 10)]
    assert moves == [(3, 4)]

def test_calculate_delta_on_csv(sample_csv_a, sample_csv_b1):
    delta = Delta()
    delta.calculate_delta(sample_csv_a, sample_csv_b1)
    assert len(delta.changesets['CSV']['changes'])