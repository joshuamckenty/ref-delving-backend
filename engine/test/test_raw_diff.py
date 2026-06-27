from urllib.parse import unquote

from openpyxl.utils.cell import (column_index_from_string,
                                 coordinate_from_string)

import engine
from engine.literals import DELVING_METADATA_SHEET


class TestRawDeltaBasics:

    def test_delving_adds_metadata_to_workbook_on_open(self, single_cell_a):
        assert (DELVING_METADATA_SHEET in single_cell_a.wb)

    def test_self_delta_is_null(self, single_cell_a):
        delta = single_cell_a.calculate_delta(single_cell_a)
        assert delta == engine.NULL_DELTA

    def test_copied_workbook_is_not_a_reference(self, single_cell_a):
        workbook_copy = single_cell_a.copy()
        workbook_copy["Sheet1!cell://A1"] = "biff"
        assert single_cell_a["Sheet1!cell://A1"].value != "biff"


class TestRawDeltaOfSheet:

    def test_sheet_added(self, single_cell_a, single_cell_b3):
        delta = single_cell_a.calculate_delta(single_cell_b3)
        assert delta[0]["target"] == "Sheet2"
        assert delta[0]["action"] == "added"

    def test_sheet_deleted(self, single_cell_b3, single_cell_b3_c1):
        delta = single_cell_b3.calculate_delta(single_cell_b3_c1)
        assert delta[0]["target"] == "Sheet1"
        assert delta[0]["action"] == "deleted"


class TestContextOfChange:

    def test_delta_contains_context_cells(self, context_a, context_a_b1):
        delta = context_a.calculate_delta(context_a_b1)
        context_cells = ["cell://B3", "cell://B4", "cell://B5",
                         "cell://C3", "cell://C5",
                         "cell://D3", "cell://D4", "cell://D5"]
        assert delta[0]["changes"]["cell://C4"]["action"] == "changed"
        for cell in context_cells:
            assert cell in delta[0]["context"]
            assert delta[0]["context"][cell]["action"] == "context"
            (col, row) = coordinate_from_string(cell[7:])
            col_idx = column_index_from_string(col)
            assert delta[0]["context"][cell]["value"] == context_a_b1.wb["Sheet1"].cell(
                row, col_idx).value


class TestRawDeltaOfCell:

    def test_long_floats(self, float_a, float_b1):
        delta = float_a.calculate_delta(float_b1)
        assert delta == engine.NULL_DELTA

    def test_cell_changed(self, single_cell_a, single_cell_b1):
        delta = single_cell_a.calculate_delta(single_cell_b1)
        assert (delta[0]["changes"]["cell://A1"])
        for key in delta[0]["changes"]:
            if delta[0]["changes"][key]["action"] == "context":
                continue
            coord = key[7:]  # trim 'cell://' from the key
            assert single_cell_a.wb["Sheet1"][coord].value == unquote(delta[0]["changes"][key]["old_value"])
            assert single_cell_b1.wb["Sheet1"][coord].value == unquote(delta[0]["changes"][key]["new_value"])

    def test_cell_added(self, single_cell_a, single_cell_b2):
        delta = single_cell_a.calculate_delta(single_cell_b2)
        assert delta[0]["target"] == "Sheet1"
        assert delta[0]["action"] == "changed"
        assert "cell://A2" in delta[0]["changes"]
        assert single_cell_a.wb["Sheet1"]["A2"].value is None

    def test_reduction_in_max_rows(self, single_cell_b2, single_cell_a):
        assert single_cell_b2.wb["Sheet1"].max_row == 2
        assert single_cell_a.wb["Sheet1"].max_row == 1
        delta = single_cell_b2.calculate_delta(single_cell_a)
        assert len(delta) > 0  # we should have some changesets
        assert len(delta[0]["row_changes"]["deleted"]) == 1

    def test_reduction_in_min_rows(self, single_cell_b4, single_cell_a):
        assert single_cell_b4.wb["Sheet1"].min_row == 2
        assert single_cell_a.wb["Sheet1"].min_row == 1
        delta = single_cell_b4.calculate_delta(single_cell_a)
        assert len(delta) > 0
        assert len(delta[0]["row_changes"]['deleted']) == 1
        assert 'row://1' in delta[0]["row_changes"]['deleted']
        assert len(delta[0]["changes"]) == 2
        assert delta[0]["changes"]['cell://A1']['old_value'] is None
        assert delta[0]["changes"]['cell://A1']['new_value'] == 'foo'
        assert "cell://A1" in delta[0]["changes"]
        assert delta[0]["row_changes"]['deleted']['row://1']['cells'] == {}  # it was an empty row

    def test_diagonal_move_is_two_cell_changes(self, single_cell_b4, single_cell_a):
        assert single_cell_b4.wb["Sheet1"].min_row == 2
        assert single_cell_a.wb["Sheet1"].min_row == 1
        delta = single_cell_b4.calculate_delta(single_cell_a)
        assert len(delta) > 0
        assert len(delta[0]["row_changes"]['deleted']) == 1
        assert 'row://1' in delta[0]["row_changes"]['deleted']

        assert len(delta[0]["changes"]) == 2
        assert "cell://A1" in delta[0]["changes"]
        assert "cell://B1" in delta[0]["changes"]

        assert delta[0]["changes"]['cell://A1']['old_value'] is None
        assert delta[0]["changes"]['cell://A1']['new_value'] == 'foo'
        assert delta[0]["changes"]['cell://B1']['old_value'] == 'foo'
        assert delta[0]["changes"]['cell://B1']['new_value'] is None

        assert delta[0]["row_changes"]['deleted']['row://1']['cells'] == {}  # it was an empty row
