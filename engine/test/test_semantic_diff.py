from engine import LabelledWB
# from fuzzywuzzy import fuzz
from Levenshtein import distance, ratio


class TestEngineSemanticDelta:

    def test_sheet_has_labels(self, labelled_a):
        assert "segment_column" in labelled_a.semantics["Sheet1"]

    def test_get_cell_label(self, labelled_a):
        cell = labelled_a["Sheet1!cell://C2"]
        assert "Product" in labelled_a.label_of_cell(cell, "C2")["column"]

    def test_cell_has_key_fields(self, labelled_a):
        cell = labelled_a["Sheet1!cell://C2"]
        for x in ["rep_column", "year_column", "month_number_column"]:
            assert x in labelled_a.key_of_cell(cell, "C2")

    def test_labelled_delta(self, labelled_a, labelled_a_b1):
        delta = labelled_a.calculate_delta(labelled_a_b1)
        for changeset in delta:
            if changeset["target"] == "Sheet1":
                assert "Product" in changeset["changes"]["cell://C2"]["labels"]["column"]

    def test_compare_semantics(self, labelled_a, labelled_a_b1, single_cell_a):
        sem_a = labelled_a.semantic_hash()
        sem_b = labelled_a_b1.semantic_hash()
        single_semantic = LabelledWB(single_cell_a.sheet_path)
        sem_c = single_semantic.semantic_hash()
        assert sem_a != sem_b
        dist = distance(sem_a, sem_b)
        assert dist < 16
        rat = ratio(sem_a, sem_b)
        assert rat > .99

        dist = distance(sem_a, sem_c)
        assert dist > 50

        rat = ratio(sem_a, sem_c)
        assert rat < 0.01
