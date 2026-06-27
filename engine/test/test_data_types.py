from pprint import pprint
from engine.cell_change import float_is_different, is_different
from engine.delvewb import NULL_DELTA, DelveWorkbook
from openpyxl.cell.cell import TYPE_NUMERIC, TYPE_FORMULA, TYPE_STRING, TYPE_BOOL


class TestDataTypes:

    def test_engine_collects_data_types_for_changes(self, data_types_a: DelveWorkbook, data_types_b1: DelveWorkbook):
        delta = data_types_a.calculate_delta(data_types_b1)
        pprint(delta)
        assert "new_data_type" in delta[0]["changes"]["cell://B3"]
        assert delta[0]["changes"]["cell://B3"]["new_data_type"] == TYPE_NUMERIC

    def test_apply_delta_uses_data_types(self, data_types_a: DelveWorkbook, data_types_b1: DelveWorkbook):
        delta = data_types_a.calculate_delta(data_types_b1)
        target_wb = data_types_a.copy()
        target_wb.apply_delta(delta)

        review_cell = target_wb.wb['Sheet1']['B3']
        assert review_cell.data_type == TYPE_NUMERIC

    def test_floating_point(self, floating_point_a: DelveWorkbook):
        new_path = f"{floating_point_a.sheet_path[:-5]}.merged.new.xlsx"
        copy_wb = floating_point_a.clone(new_path)
        assert copy_wb.wb['Correlation table']['B6'].value == floating_point_a.wb['Correlation table']['B6'].value
        cell = copy_wb.wb['Correlation table']['B6']
        # cell.value = -0.10489680329713616
        copy_wb.save()
        compare_wb = DelveWorkbook(new_path)
        assert not is_different(compare_wb.wb['Correlation table']['B6'], floating_point_a.wb['Correlation table']['B6'])

    def test_floating_point_with_big_characteristic_part(self):
        same_test_pairs = [(286729.80720169947, 286729.8072016995),
                           (383.36305412952885, 383.3630541295288),
                           (7.8471307813018605, 7.84713078130186),
                           (251019824.00000003, 251019824),
                           (32073428.000000004, 32073428),
                           (1.3321666333365749e-176, 1.332166633336575e-176),
                           (3.7345477219985997e-122, 3.7345477219986e-122),
                           (1.8017320148467004e11, 1.8017320148467e11),
                           (373.45477219985997e-124, 3.7345477219986e-122)]
        for (before, after) in same_test_pairs:
            assert not float_is_different(before, after)

        different_test_pairs = [(286729.807, 286729.806),
                                (383.36305412952, 383.3630541295288),
                                (251019824.0000003, 251019824),
                                (1.3321666333365e-176, 1.3321666333366e-176)]
        for (before, after) in different_test_pairs:
            assert float_is_different(before, after)
