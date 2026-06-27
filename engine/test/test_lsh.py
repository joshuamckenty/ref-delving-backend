
from engine.lsh import shingle_string


def test_shingle_string():
    assert shingle_string("foo", 5) == {"foo"}
    assert shingle_string("foo", 2) == {"fo", "oo"}
