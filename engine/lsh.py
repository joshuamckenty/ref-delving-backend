from engine.translator import Translator
from openpyxl.cell.cell import TYPE_NUMERIC, TYPE_FORMULA, TYPE_STRING, TYPE_BOOL

from typing import List, Union
from openpyxl.cell.cell import TYPE_FORMULA
from openpyxl.cell.read_only import EmptyCell, ReadOnlyCell
#from blake3 import blake3
from datasketch import MinHash
from engine.translator import Translator
from openpyxl.cell.read_only import EmptyCell


LSH_NUM_PERMUTATIONS = 128
LSH_SENSITIVITY_THRESHOLD = 0.5
SHINGLE_LENGTH = 7


def min_hash(opxl_row: List[Union[ReadOnlyCell, EmptyCell, None]]):
    min_hash = MinHash(num_perm=LSH_NUM_PERMUTATIONS)
    [min_hash.update(shingle.encode('utf8')) for shingle in shingle_row(opxl_row)]
    return min_hash


def shingle_row(row):
    shingles = set()
    for index, cell in enumerate(row):
        cell_shingles = shingle_cell(cell)
        shingles = shingles.union(cell_shingles)
    return shingles


def shingle_cell(cell):
    if isinstance(cell, EmptyCell) or not cell.value:
        return set()

    shingles = set()
    if cell.data_type == TYPE_FORMULA:
        formula = cell.value
        shingles.add(Translator(formula, cell.coordinate).to_r1c1())
        shingles.add(Translator(formula, cell.coordinate).anonymize_rows_and_cols())
        shingles.add(Translator(formula, cell.coordinate).anonymize_rows())
    else:
        shingles = shingle_string(str(cell.value), K=SHINGLE_LENGTH)
    return shingles


def shingle_string(str, K=8):
    shingles = set()
    if len(str) < K:
        return {str}
    for i in range(len(str)-K+1):
        shingle = str[i:i+K]
        shingles.add(shingle)
    return shingles
