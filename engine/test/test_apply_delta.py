import engine
import pytest


class TestEngineApplyDelta:

    def test_apply_single_cell_delta(self, single_cell_a, single_cell_b1):
        """Given WBs `a` and b1, applying the delta between them to `a` should yield b1"""
        delta = single_cell_a.calculate_delta(single_cell_b1)
        target_wb = single_cell_a.copy()
        target_wb.apply_delta(delta)

        # The delta between target and `a` should be a null delta
        final_delta = target_wb.calculate_delta(single_cell_b1)
        assert final_delta == engine.NULL_DELTA

        # The WB Hash should be equal
        assert single_cell_b1.hash == target_wb.hash

        new_path = f"{single_cell_b1.sheet_path[:-5]}.new.xlsx"
        target_wb.save(new_path)

    def test_apply_three_legged_delta(self, single_cell_a, single_cell_b1, single_cell_b2):
        """Delta has one changed cell, will be applied to a cousin target."""
        left_delta = single_cell_a.calculate_delta(single_cell_b1)
        right_delta = single_cell_a.calculate_delta(single_cell_b2)

        target_left_wb = single_cell_b2.copy()
        target_left_wb.apply_delta(left_delta)
        target_left_wb.save(f"{target_left_wb.sheet_path[:-5]}.new.xlsx")

        target_right_wb = single_cell_b1.copy()
        target_right_wb.apply_delta(right_delta)
        target_right_wb.save(f"{target_right_wb.sheet_path[:-5]}.new.xlsx")

        final_delta = target_left_wb.calculate_delta(target_right_wb)
        assert final_delta == engine.NULL_DELTA

    def test_reject_unmatched_delta(self, single_cell_a, single_cell_b1, delete_row_a):
        ambiguous_delta = single_cell_a.calculate_delta(single_cell_b1)
        target_wb = delete_row_a.copy()
        with pytest.raises(Exception) as e_info:
            target_wb.apply_delta(ambiguous_delta)

    def test_apply_changes_hashes(self, single_cell_a, single_cell_b1):
        delta = single_cell_a.calculate_delta(single_cell_b1)
        target_wb = single_cell_a.copy()
        initial_hash = target_wb.hash
        target_wb.apply_delta(delta)
        assert initial_hash != target_wb.hash

    def test_apply_sheet_level_changes(self, multiple_sheets_a, multiple_sheets_b):
        delta = multiple_sheets_a.calculate_delta(multiple_sheets_b)
        target_wb = multiple_sheets_a.copy()
        source_wb = multiple_sheets_b.copy()
        target_wb.apply_delta(delta, source_wb=source_wb)

        final_delta = target_wb.calculate_delta(multiple_sheets_b)
        assert final_delta == engine.NULL_DELTA
        assert multiple_sheets_b.hash == target_wb.hash

        oldsheets = multiple_sheets_b.compute_sheet_properties()
        newsheets = target_wb.compute_sheet_properties()
        assert oldsheets == newsheets

        new_path = f"{multiple_sheets_b.sheet_path[:-5]}.new.xlsx"
        target_wb.save(new_path)

    def test_applying_delta_to_add_sheet(self, review_multisheet_a, review_multisheet_b3):
        origin_wb = review_multisheet_a.copy()
        new_sheet_wb = review_multisheet_b3
        new_sheet_name = "Sheet will be deleted"  # awkward name pragma handy fixture -ccm
        assert new_sheet_name not in origin_wb.wb.get_sheet_names()

        delta = origin_wb.calculate_delta(new_sheet_wb)
        origin_wb.apply_delta(delta, source_wb=new_sheet_wb, force=True)

        assert new_sheet_name in origin_wb.wb.get_sheet_names()
        assert origin_wb.wb[new_sheet_name]['B6'].value == "This'll be gone, don't you sweat it"

    def test_applying_delta_to_deleted_sheet_restores_sheet(self, review_multisheet_a, review_multisheet_b2, review_multisheet_b3):
        common_left_1 = review_multisheet_a             # Sheets: 'Sheet1', 'Other Stuff'
        target_left_2 = review_multisheet_b2.copy()     # Sheets: 'Sheet1', 'Renamed Other Stuff'
        proposed_right_3 = review_multisheet_b3         # Sheets: 'Sheet1', 'Other Stuff', 'Sheet will be deleted'

        # 'Other Stuff' was renamed to 'Renamed Other Stuff'
        assert 'Other Stuff' not in target_left_2.wb.get_sheet_names()

        # Shows, albeit confusingly, that 'Sheet will be deleted' is added
        common_x_proposed_delta = common_left_1.calculate_delta(proposed_right_3)
        assert 'Other Stuff' in [changeset['target'] for changeset in common_x_proposed_delta]

        # 'Other Stuff' is restored because it exists in proposed_right_3
        target_left_2.apply_delta(common_x_proposed_delta, source_wb=proposed_right_3, force=True)

        assert 'Other Stuff' in target_left_2.wb.get_sheet_names()
        assert 'Sheet will be deleted' in target_left_2.wb.get_sheet_names()
        empty_delta = target_left_2.calculate_delta(proposed_right_3, only_sheet='Other Stuff')
        assert empty_delta == []

    def test_apply_delta_deleting_missing_sheet(self, review_multisheet_a):
        delta = [{'target': 'not in target', 'action': 'deleted'}]
        target = review_multisheet_a.copy()
        assert "not in target" not in target.wb.get_sheet_names()
        try:
            target.apply_delta(delta, force=True)
        except Exception as e:
            assert False, f"deleting a non existant sheet raised unexpected exception {e}"\


    def test_apply_delta_raises_error_if_source_is_missing_sheet(self, review_multisheet_a):
        delta = [{'target': 'not in target', 'action': 'added'}]
        target = review_multisheet_a.copy()
        with pytest.raises(Exception) as e:
            target.apply_delta(delta, source_wb=review_multisheet_a, force=True)
        assert "Source_wb missing sheet source for not in target" in str(e.value)
