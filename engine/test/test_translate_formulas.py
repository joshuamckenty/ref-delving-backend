from engine.test.make_mocked_opxl import make_mocked_opxl_cell
from engine.translator import Translator
from openpyxl.cell.cell import TYPE_FORMULA


def test_formula_to_r1c1():

    # PRAGMA: Currently we do not support named ranges here, but in theory that shouldn't affect hashing?

    origin = "D1"
    test_cases = ["=B1", "=B1:C2", "=$B1", "=B$1", "=$B$1", "=$B1:$C2", "=B$1:C$2", "=$B$1:$C$2", "=3:4", "=A:B"]

    # for origin of D1
    expect = ["=R[0]C[-2]", "=R[0]C[-2]:R[1]C[-1]", "=R[0]C2", "=R1C[-2]", "=R1C2",
              "=R[0]C2:R[1]C3", "=R1C[-2]:R2C[-1]", "=R1C2:R2C3", "=R[2]:R[3]", "=C[-3]:C[-2]"]
    # regular formula: A1, B1, etc.
    # row absolute: A$1, B$1, etc.
    # col absolute: $A1, $B1, etc.
    # both absolute: $A$1, $B$1, etc.

    # r1c1 formula: R[0]C[0], R[0]C[1], etc.
    # r1c1 abs: R0C[1], R2C2, R[1]C2 etc.

    for i, test_case in enumerate(test_cases):
        translated = Translator(test_case, origin).to_r1c1()
        print(test_case, translated, 'pass: ', translated == expect[i])
        assert translated == expect[i]


def test_anon_references():
    anon = Translator("=B1+$C$2", "D1").anonymize_rows_and_cols()
    assert anon == "={1}+$C$2"


def test_r1c1_translation():
    formula_a = "=A1+$B$2"
    formula_b = "=A1+B2"
    origin = "B1"
    translated_a = Translator(formula_a, origin).to_r1c1()
    translated_b = Translator(formula_b, origin).to_r1c1()
    assert translated_a != translated_b


def test_convert_formulas_to_r1c1_format(hashing_r1c1):

    found_formula = False
    sheet1 = hashing_r1c1.wb["Sheet1"]
    for row in sheet1:
        for cell in [cell for cell in row if cell.data_type == TYPE_FORMULA]:
            found_formula = True
            formula = cell.value
            r1c1_format = Translator(formula, cell.coordinate).to_r1c1()
            expected_value = None
            try:
                next_cell = row[cell.column]  # 0 based index, so we add 1 because we want next 1, but -1.
                expected_value = next_cell.value
            except AttributeError:
                raise Exception("Bad formula test in " + cell.coordinate +
                                ": formula conversion tests expect a cell to the right of the formula cell with the expected r1c1 format")

            assert r1c1_format == expected_value

    assert found_formula


def test_r1c1_prepare_cell_for_hashing(hash_r1c1_basic_a, hash_r1c1_basic_b1):

    left_sheet1_hashes = hash_r1c1_basic_a.hashes('Sheet1')
    right_sheet1_hashes = hash_r1c1_basic_b1.hashes('Sheet1')

    assert left_sheet1_hashes[1] == right_sheet1_hashes[2]


def test_anonymized_row_and_col_tokens():

    matches = [
        # test simple rel and abs value
        # simple reference a1 => {token_count}?
        # fixed column ref => $A{token_count}
        # fixed row ref => {token_count}{row_number}

        # =A -> ={1}                                tokens A -> 1
        # =A1 -> ={1}                               tokens 1 -> 1
        # =A1:B1 -> ={1}:{2}                        tokens A1 -> 1, B1 -> 2
        # =B1:A1 -> ={1}:{2}                        tokens B1 -> 1, A2 -> 2
        # =$A1 -> =$A{1}                            tokens (ignore $A) A1 -> 1
        # =$A1 + $B1 -> =$A{1} + $B{1}              tokens: (ignore $A) A1 -> 1, (ignore $B) B1 -> 1

        # tokenize every unique ref in formula, excluding abs ref chunks

        ("=A", "={1}"),
        ("=A1", "={1}"),
        ("=A2:B1", "={1}:{2}"),
        ("=$A2:B1", "=$A{1}:{2}"),
        ("=A$2:B1", "={1}$2:{2}"),
        ("=A2:$B1", "={1}:$B{2}"),
        ("=A2:B$1", "={1}:{2}$1"),
        ("=$A$2:B1", "=$A$2:{1}"),
        ("=A$2:$B1", "={1}$2:$B{2}"),
        ("=A$2:B$1", "={1}$2:{2}$1"),
        ("=A2:$B$1", "={1}:$B$1"),
        ("=$A$2:$B1", "=$A$2:$B{1}"),
        ("=A$2:$B$1", "={1}$2:$B$1"),
        ("=$A$2:$B$1", "=$A$2:$B$1"),

        # test range
        ("=SUM(D2:D7)",
            "=SUM({1}:{2})"),
        # test multiple formulas in a cell, refs are counted and re-used when they're the same
        ("=CONCAT(\"with interest\", SUM(A1:A) + SUMTOTAL(D16:D19) / SUM(A1:D16))",
            "=CONCAT(\"with interest\", SUM({1}:{2}) + SUMTOTAL({3}:{4}) / SUM({1}:{3}))"),

        # ensure multiple fixed references are preserved
        ("=$A$2 * SUM(D2:D19) / E$1 + $B52",
            "=$A$2 * SUM({1}:{2}) / {3}$1 + $B{4}"),
    ]
    for given, expect in matches:

        given_cell = make_mocked_opxl_cell("A", 1, given, TYPE_FORMULA)
        translated = Translator(given, given_cell.coordinate).anonymize_rows_and_cols()

        assert expect == translated


def test_anonymized_row_tokens():
    matches = [
        # test simple rel and abs value
        ("=A", "=A"),
        ("=A1", "=A?"),
        ("=A2:B1", "=A?:B?"),
        ("=$A2:B1", "=$A?:B?"),
        ("=A$2:B1", "=A$2:B?"),
        ("=A2:$B1", "=A?:$B?"),
        ("=A2:B$1", "=A?:B$1"),
        ("=$A$2:B1", "=$A$2:B?"),
        ("=A$2:$B1", "=A$2:$B?"),
        ("=A$2:B$1", "=A$2:B$1"),
        ("=A2:$B$1", "=A?:$B$1"),
        ("=$A$2:$B1", "=$A$2:$B?"),
        ("=A$2:$B$1", "=A$2:$B$1"),
        ("=$A$2:$B$1", "=$A$2:$B$1"),

        # test range in formula
        ("=SUM(D2:D7)",
            "=SUM(D?:D?)"),
        # test multiple formulas in a cell
        ("=CONCAT(\"with interest\", SUM(A1:A) + SUMTOTAL(D16:D19) / SUM(A1:D16))",
            "=CONCAT(\"with interest\", SUM(A?:A) + SUMTOTAL(D?:D?) / SUM(A?:D?))"),
        # ensure multiple fixed references are preserved
        ("=$A$2 * SUM(D2:D19) / E$1",
            "=$A$2 * SUM(D?:D?) / E$1")
    ]
    for given, expect in matches:

        given_cell = make_mocked_opxl_cell("A", 1, given, TYPE_FORMULA)
        anonymized_rows = Translator(given, given_cell.coordinate).anonymize_rows()

        assert expect == anonymized_rows
