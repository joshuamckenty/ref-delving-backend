
def test_cell_change_types_summary(change_types_a, change_types_b1):
    delta = change_types_a.calculate_delta(change_types_b1)

    assert delta[0]["summary"]["cell_changes"]["data"]["added"] == 1
    assert delta[0]["summary"]["cell_changes"]["data"]["deleted"] == 1
    assert delta[0]["summary"]["cell_changes"]["data"]["changed"] == 1
    assert delta[0]["summary"]["cell_changes"]["data"]["mutated"] == 1

    assert delta[0]["summary"]["cell_changes"]["formula"]["added"] == 1
    assert delta[0]["summary"]["cell_changes"]["formula"]["deleted"] == 1
    assert delta[0]["summary"]["cell_changes"]["formula"]["changed"] == 1
    assert delta[0]["summary"]["cell_changes"]["formula"]["mutated"] == 1

    assert delta[0]["summary"]["changed_rows"] == [2, 3, 4, 5]
    assert delta[0]["summary"]["changed_cols"] == ["C", "D"]
    # max_cols = D, max_rows = 5, context shouldn't extend past that.
    assert delta[0]["summary"]["context_cols"] == ["B", "C", "D"]
    assert delta[0]["summary"]["context_rows"] == [1, 2, 3, 4, 5]


def test_summary_counts_rows_moved(complex_row_moves_a, complex_row_moves_b1):
    delta = complex_row_moves_a.calculate_delta(complex_row_moves_b1)

    assert delta[0]["summary"]["changed_rows"] == [1, 4, 6, 7, 8, 10]
    assert delta[0]["summary"]["changed_cols"] == ["A", "B", "C", "D", "E", "F", "G", "H"]
    assert delta[0]["summary"]["row_changes"]["inserted"] == 2
    assert delta[0]["summary"]["row_changes"]["moved"] == 1
    assert delta[0]["summary"]["row_changes"]["deleted"] == 1


def test_cells_from_inserted_rows_not_counted_in_cell_adds(complex_row_moves_a, complex_row_moves_b1):
    delta = complex_row_moves_a.calculate_delta(complex_row_moves_b1)
    assert delta[0]["summary"]["cell_changes"]["data"]["added"] == 1


def test_empty_row_insertions_dont_add_column_changes(move_row_simple_a, move_row_simple_b):
    delta = move_row_simple_a.calculate_delta(move_row_simple_b)
    assert delta[0]["summary"]["row_changes"]["inserted"] == 1
    assert delta[0]["summary"]["changed_rows"] == [1]
    assert delta[0]["summary"]["changed_cols"] == []
    assert delta[0]["summary"]["context_cols"] == ["A", "B", "C", "D", "E", "F"]
    assert delta[0]["summary"]["context_rows"] == [1, 2]


def test_big_set_of_empty_columns(add_row_a_b1, add_row_a_b4):
    delta = add_row_a_b1.calculate_delta(add_row_a_b4)
    assert delta[0]["summary"]["changed_rows"] == [2, 5]
    assert delta[0]["summary"]["changed_cols"] == ["A", "B", "C", "J", "AA", "AD"]
    assert delta[0]["summary"]["context_rows"] == [1, 2, 3, 4, 5, 6]
    assert delta[0]["summary"]["context_cols"] == ['A', 'B', 'C', 'J', 'Z', 'AA', 'AB', 'AC', 'AD']


def test_big_set_of_empty_rows(add_row_a_b4, add_row_a_b5):
    delta = add_row_a_b4.calculate_delta(add_row_a_b5)
    # finding all the empty rows as changed rows, we'll want to fix that, but not today.
    assert delta[0]["summary"]["changed_rows"] == [7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27]
    assert delta[0]["summary"]["changed_cols"] == ["A", "AA"]
    assert delta[0]["summary"]["context_cols"] == ["A", "B", "Z", "AA", "AB"]
    assert delta[0]["summary"]["context_rows"] == [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27]


def test_row_moves_have_context_cells_for_row_before_after_and_self(complex_row_moves_multirange_a, complex_row_moves_multirange_b1):
    delta = complex_row_moves_multirange_a.calculate_delta(complex_row_moves_multirange_b1, only_sheet="Sheet1")
    assert delta[0]["summary"]["context_cols"] == ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'N', 'O']
    assert "cell://A5" in delta[0]["context"]
    assert delta[0]["context"]["cell://A5"]["action"] == "context"
    assert delta[0]["context"]["cell://I5"]["action"] == "sheet_context"
    assert "cell://I5" not in delta[0]["changes"]


def test_first_row_deleted(delete_row_a, delete_row_a_b2):
    delta = delete_row_a.calculate_delta(delete_row_a_b2)
    assert delta[0]["summary"]["changed_rows"] == [1]
    assert delta[0]["summary"]["context_rows"] == [1]
