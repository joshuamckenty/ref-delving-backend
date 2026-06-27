# JMC - Monkey Patching happens here

from openpyxl.descriptors.nested import NestedMinMax
from openpyxl.formula.tokenizer import Tokenizer
from openpyxl.formula.translate import Translator
from openpyxl.styles.fonts import Font
from openpyxl.utils import coordinate_to_tuple

setattr(Font, 'family', NestedMinMax(min=0, max=35.0, allow_none=True, name="family"))


def __init__(self, formula, origin):
    if not origin:
        origin = "A1"  # JMC - Workaround for malformed shared formulas
    self.row, self.col = coordinate_to_tuple(origin)
    try:
        self.tokenizer = Tokenizer(formula)
    except Exception:
        self.tokenizer = Tokenizer("=\"#BADFORMULA\"")


Translator.__init__ = __init__
