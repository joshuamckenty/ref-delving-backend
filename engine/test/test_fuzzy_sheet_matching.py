import itertools

from rapidfuzz import fuzz

from engine.delvewb import DelveWorkbook
from engine.utils import cell_is_empty, row_is_empty


def test_POC_workbooks_with_similar_sheets_are_matched(fuzzy_sheet_search_keywords_v1: DelveWorkbook,
                                                       fuzzy_sheet_search_keywords_v2: DelveWorkbook):

    sheet_name_compare = {}
    for left_sheet_name in fuzzy_sheet_search_keywords_v1.wb.sheetnames:
        sheet_name_compare[left_sheet_name] = {}
        for right_sheet_name in fuzzy_sheet_search_keywords_v2.wb.sheetnames:
            sheet_name_compare[left_sheet_name][right_sheet_name] = {
                "simple_ratio": fuzz.ratio(left_sheet_name, right_sheet_name),
                "partial_ratio": fuzz.partial_ratio(left_sheet_name, right_sheet_name),
                "token_sort_ratio": fuzz.token_sort_ratio(left_sheet_name, right_sheet_name),
                "token_set_ratio": fuzz.token_set_ratio(left_sheet_name, right_sheet_name),
            }
            sheet_name_compare[left_sheet_name][right_sheet_name]["_sum"] = sum(
                sheet_name_compare[left_sheet_name][right_sheet_name].values())

    ###

    ROWS_TO_COMPARE = 10

    sheet_header_compare = {}
    sheet_header_data = {
        "left": {},
        "right": {}
    }
    for left_sheet, right_sheet in itertools.zip_longest(fuzzy_sheet_search_keywords_v1.wb.sheetnames, fuzzy_sheet_search_keywords_v2.wb.sheetnames):

        left_rows = []
        if left_sheet:
            sheet_header_data["left"][left_sheet] = []

        right_rows = []
        if right_sheet:
            sheet_header_data["right"][right_sheet] = []

        row_iter = [fuzzy_sheet_search_keywords_v1.wb[left_sheet].iter_rows() if left_sheet else [],
                    fuzzy_sheet_search_keywords_v2.wb[right_sheet].iter_rows() if right_sheet else []]

        for row_idx, (left_row, right_row) in enumerate(itertools.zip_longest(*row_iter), start=1):
            if left_sheet:
                if not row_is_empty(left_row) and len(left_rows) <= ROWS_TO_COMPARE:
                    left_rows.append(row_idx)
                    for cell in [cell for cell in left_row if not cell_is_empty(cell)]:
                        sheet_header_data["left"][left_sheet].append(cell.value)

            if right_sheet:
                if not row_is_empty(right_row) and len(right_rows) <= ROWS_TO_COMPARE:
                    right_rows.append(row_idx)
                    for cell in [cell for cell in right_row if not cell_is_empty(cell)]:
                        sheet_header_data["right"][right_sheet].append(cell.value)

            if len(left_rows) > ROWS_TO_COMPARE and len(right_rows) > ROWS_TO_COMPARE:
                break

    for left_sheet in sheet_header_data['left']:
        sheet_header_compare[left_sheet] = {}
        for right_sheet in sheet_header_data['right']:
            sheet_header_compare[left_sheet][right_sheet] = {
                "simple_ratio": fuzz.ratio(sheet_header_data['left'][left_sheet], sheet_header_data['right'][right_sheet]),
                "partial_ratio": fuzz.partial_ratio(sheet_header_data['left'][left_sheet], sheet_header_data['right'][right_sheet]),
                "token_sort_ratio": fuzz.token_sort_ratio(sheet_header_data['left'][left_sheet], sheet_header_data['right'][right_sheet]),
                "token_set_ratio": fuzz.token_set_ratio(sheet_header_data['left'][left_sheet], sheet_header_data['right'][right_sheet]),
            }
            sheet_header_compare[left_sheet][right_sheet]["_sum"] = sum(sheet_header_compare[left_sheet][right_sheet].values())

    ordered_matches = {
        "by_sheet_name": {
            left_sheet_name: sorted(
                [
                    (k, v['_sum']) for k, v in sheet_name_compare[left_sheet_name].items()
                ], key=lambda x: x[1], reverse=True
            ) for left_sheet_name in sheet_name_compare
        },
        "by_sheet_header": {
            left_sheet_name: sorted(
                [
                    (k, v['_sum']) for k, v in sheet_header_compare[left_sheet_name].items()
                ], key=lambda x: x[1], reverse=True
            ) for left_sheet_name in sheet_header_compare
        }
    }

    sheet_map = {}
    for left_sheet_name in ordered_matches['by_sheet_name']:
        for right_sheet_name, _ in ordered_matches['by_sheet_name'][left_sheet_name]:
            if right_sheet_name not in sheet_map.values():

                best_sheet_by_name = ordered_matches['by_sheet_name'][left_sheet_name][0][0]
                best_sheet_by_header = ordered_matches['by_sheet_header'][left_sheet_name][0][0]

                best_right_sheet = best_sheet_by_name if best_sheet_by_name == best_sheet_by_header else None

                sheet_map[left_sheet_name] = {
                    "right_sheet": best_right_sheet,
                    "best_match": {
                        "by_sheet_name": ordered_matches['by_sheet_name'][left_sheet_name][0][1],
                        "by_sheet_header": ordered_matches['by_sheet_header'][left_sheet_name][0][1],
                    },
                    "other_matches": {
                        "by_sheet_name": dict([(k, v) for k, v in ordered_matches['by_sheet_name'][left_sheet_name] if k != right_sheet_name]),
                        "by_sheet_header": dict([(k, v) for k, v in ordered_matches['by_sheet_header'][left_sheet_name] if k != right_sheet_name])
                    }
                }
                break

    assert sheet_map['Saved Keywds - Clean Copy Scan']['right_sheet'] == 'Clean copy'
    assert sheet_map['List of wax crayons']['right_sheet'] is None
    assert sheet_map['Imaginary leviathans']['right_sheet'] == 'Leviathans'
