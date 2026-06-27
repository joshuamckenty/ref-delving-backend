import pytest


class TestChangeTypes:

    def test_delta_marks_data_changed_OLD(self, single_cell_a, single_cell_b1):
        delta = single_cell_a.calculate_delta(single_cell_b1)
        assert "action" in delta[0]["changes"]["cell://A1"]
        assert "cell_type" in delta[0]["changes"]["cell://A1"]
        assert "old_cell_type" in delta[0]["changes"]["cell://A1"]
        assert delta[0]["changes"]["cell://A1"]["action"] == 'changed'
        assert delta[0]["changes"]["cell://A1"]["cell_type"] == 'data'

    def test_delta_marks_changes_correctly(self, change_types_a, change_types_b1, change_types_delta):
        delta = change_types_a.calculate_delta(change_types_b1)
        assert delta == change_types_delta
