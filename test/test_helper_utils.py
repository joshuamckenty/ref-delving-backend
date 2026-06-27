# utility functions for running tests

import random
from typing import List
from engine.utils import parse_target_scheme


def has_only_rows(changeset_dict, rows):
    found = set()
    for key in changeset_dict.keys():
        found.add(int(key[8:]))
    return found.issubset(rows)


def max_row_in_set(changeset_dict):
    return max(int(k[8:]) for k in changeset_dict.keys())


def row_is_in_set(row: int, changeset_dict):
    return row in [int(k[8:]) for k in changeset_dict.keys()]


def col_is_in_set(col: str, changeset_dict):
    return col in [
        col for (kind, col, row) in [parse_target_scheme(k) for k in changeset_dict.keys()]
    ]


def order_of_dict_keys_match(a, b):
    return all([x == y for (x, y) in zip(list(a.keys()), list(b.keys()))])


def make_dict_of_cells(rows: List[int], cols: List[str], randomize_order=False, by_row=False):
    if by_row:
        d = {f"cell://{col}{row}": "" for row in rows for col in cols}
    else:
        d = {f"cell://{col}{row}": "" for col in cols for row in rows}

    if randomize_order:
        return {k: d[k] for k in random.sample(list(d.keys()), len(d.keys()))}
    return d


def make_dict_of_rows(rows: List[int], randomize_order=False):
    d = {f"cell://{row}": "" for row in rows}

    if randomize_order:
        return {k: d[k] for k in random.sample(list(d.keys()), len(d.keys()))}
    return d
