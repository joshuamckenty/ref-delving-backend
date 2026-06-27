"""
This module contains code to translate formulae across cells in a worksheet.

The idea is that if A1 has formula "=B1+C1", then translating it to cell A2
results in formula "=B2+C2". The algorithm relies on the formula tokenizer
to identify the parts of the formula that need to change.

"""

import re
from openpyxl.formula.tokenizer import Token, Tokenizer
from openpyxl.formula.translate import Translator as OPXLTranslator
from openpyxl.utils import coordinate_to_tuple

CELL_ABS_REF_RE = re.compile(r"(?P<col>\$?[A-Za-z]{1,3})?(?P<row>\$?[1-9][0-9]{0,6})?$")


class Translator(OPXLTranslator):

    def abs_coordinate_to_tuple(cls, row_str, col_str):
        """
        Convert an absolute coordinate to a tuple
        """
        coords = coordinate_to_tuple(f"{col_str.replace('$', '')}{row_str.replace('$', '')}")
        return ((row_str.startswith('$'), coords[0]), (col_str.startswith('$'), coords[1]))

    def translate_row(cls, row_str, rdelta):
        """
        Translate a range row-snippet by the given number of rows.
        """

        (is_absolute, row), _ = cls.abs_coordinate_to_tuple(row_str, 'A')
        if is_absolute:
            return f"R{row}"
        else:
            return f"R[{row - rdelta}]"

    def translate_col(cls, col_str, cdelta):
        """
        Translate a range col-snippet by the given number of columns
        """

        _, (is_absolute, col) = cls.abs_coordinate_to_tuple('1', col_str)
        if is_absolute:
            return f"C{col}"
        else:
            return f"C[{col - cdelta}]"

    def translate_range_r1c1(cls, range_str, rdelta, cdelta):
        """
        Translate an A1-style range reference to the destination cell.

        `rdelta`: the row offset to add to the range
        `cdelta`: the column offset to add to the range
        `range_str`: an A1-style reference to a range. Potentially includes
                     the worksheet reference. Could also be a named range.

        """
        ws_part, range_str = cls.strip_ws_name(range_str)
        match = cls.ROW_RANGE_RE.match(range_str)  # e.g. `3:4`
        if match is not None:
            return (ws_part + cls.translate_row(match.group(1), rdelta) + ":"
                    + cls.translate_row(match.group(2), rdelta))
        match = cls.COL_RANGE_RE.match(range_str)  # e.g. `A:BC`
        if match is not None:
            return (ws_part + cls.translate_col(match.group(1), cdelta) + ':'
                    + cls.translate_col(match.group(2), cdelta))
        if ':' in range_str:  # e.g. `A1:B5`
            # The check is necessarily general because range references can
            # have one or both endpoints specified by named ranges. I.e.,
            # `named_range:C2`, `C2:named_range`, and `name1:name2` are all
            # valid references. Further, Excel allows chaining multiple
            # colons together (with unclear meaning)
            return ws_part + ":".join(
                cls.translate_range_r1c1(piece, rdelta, cdelta)
                for piece in range_str.split(':'))
        match = cls.CELL_REF_RE.match(range_str)
        if match is None:  # Must be a named range
            return range_str

        row = cls.translate_row(match.group(2), rdelta)
        col = cls.translate_col(match.group(1), cdelta)

        return (ws_part + f"{row}{col}")

    def to_r1c1(self):
        """
        Convert the formula into R1C1 notation.

        The formula is converted into R1C1

        """
        tokens = self.get_tokens()
        if not tokens:
            return ""
        elif tokens[0].type == Token.LITERAL:
            return tokens[0].value
        out = ['=']
        for token in tokens:
            if (token.type == Token.OPERAND
                    and token.subtype == Token.RANGE):

                translated = self.translate_range_r1c1(token.value, self.row, self.col)
                out.append(translated)
            else:
                out.append(token.value)
        return "".join(out)

    def anonymize_rows_and_cols(self):
        """
        Anonymize the References in the formula
        example, =SUM(A1:B2) + SUM(D2:A1) -> =SUM({1}:{2}) + SUM({3}:{1})
        Absolute references are left alone.
        """
        tokens = self.get_tokens()
        if not tokens:
            return ""
        elif tokens[0].type == Token.LITERAL:
            return tokens[0].value
        out = ['=']
        anon_tokens = {}  # every time we find a reference, we re-use its anonymized value
        for token in tokens:
            if (token.type == Token.OPERAND
                    and token.subtype == Token.RANGE):
                anonymized_range = anonymize_rows_and_cols(token.value, anon_tokens)
                out.append(anonymized_range)
            else:
                out.append(token.value)
        return "".join(out)

    def anonymize_rows(self):
        """
        Anonymize the rows in the formula
        example, =SUM(A1:B2) + SUM(D2:A1) -> =SUM(A?:B?) + SUM(D?:A?)
        """
        tokens = self.get_tokens()
        if not tokens:
            return ""
        elif tokens[0].type == Token.LITERAL:
            return tokens[0].value
        out = ['=']
        for token in tokens:
            if (token.type == Token.OPERAND
                    and token.subtype == Token.RANGE):
                anonymized_range = anonymize_rows_in_range(token.value)
                out.append(anonymized_range)
            else:
                out.append(token.value)
        return "".join(out)


def anonymize_rows_in_range(range_str: str):
    """
    Anonymize the rows in a range, ignoring absolute refs
    example:

    =A1"        -> "=A?"
    =A1"        -> "=A"
    =A2:B1"     -> "=A?:B?"
    =$A2:B1"    -> "=$A?:B?"
    =A$2:B1"    -> "=A$2:B?"
    =A2:$B1"    -> "=A?:$B?"
    =A2:B$1"    -> "=A?:B$1"
    =$A$2:B1"   -> "=$A$2:B?"
    =A$2:$B1"   -> "=A$2:$B?"
    =A$2:B$1"   -> "=A$2:B$1"
    =A2:$B$1"   -> "=A?:$B$1"
    =$A$2:$B1"  -> "=$A$2:$B?"
    =A$2:$B$1"  -> "=A$2:$B$1"
    =$A$2:$B$1" -> "=$A$2:$B$1"

    """

    range_parts = range_str.split(':')

    def anonymize_row_in_range_part(part):
        return re.sub(r'(?<!\$)\d+', '?', part)
    return ':'.join([anonymize_row_in_range_part(range_part) for range_part in range_parts])


def anonymize_rows_and_cols(range_str: str, anon_tokens: dict):
    """
    Split a range into references, isolating absolute refs
    # example: A1:B2 -> [A1, B2]
    example: $A1:B2 -> [$A, 1, B2]
    example: A1:$B2 -> [A1, $B, 2]
    """

    def token_for_fragment(fragment):
        fragment = str(fragment)
        if fragment in anon_tokens:
            return anon_tokens[fragment]
        else:
            next_token_id = len(anon_tokens) + 1
            token = '{' + f'{next_token_id}' + '}'
            anon_tokens[fragment] = token
            return token

    def anonymize_ref(ref):
        matches = CELL_ABS_REF_RE.match(ref)
        if matches:
            col = matches.group('col') or ''
            row = matches.group('row') or ''

            if not col.startswith('$') and not row.startswith('$'):
                return token_for_fragment(f"{col}{row}")
            elif col.startswith('$') and not row.startswith('$'):
                return f"{col}{token_for_fragment(row)}"
            elif not col.startswith('$') and row.startswith('$'):
                return f"{token_for_fragment(col)}{row}"
            else:
                return f"{col}{row}"

    left_anon_range = anonymize_ref(range_str.split(':')[0])
    right_anon_range = f':{anonymize_ref(range_str.split(":")[1])}' if ':' in range_str else ''

    return f"{left_anon_range}{right_anon_range}"
