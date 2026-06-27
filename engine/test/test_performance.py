import functools
import time
import pytest
from api.models.test.test_delta_model import prep_delta
from engine.delta import Delta
from engine.delvewb import DelveWorkbook
from multiprocessing import Pool


class TestRawDeltaPerformance:

    @pytest.mark.slow
    def test_evil_delta(self, evil_sheet_a, evil_sheet_b1, evil_sheet_b2):
        delta = evil_sheet_a.calculate_delta(evil_sheet_b1)
        assert len(delta) == 0
        delta = evil_sheet_a.calculate_delta(evil_sheet_b2)
        assert len(delta[0]["changes"]) == 100 * 1000

    @pytest.mark.slow
    def test_finance_sheets(self, big_finance, big_finance_b1):
        sheets = big_finance.wb.sheetnames
        func = functools.partial(calc_one_sheet, left_path=big_finance.sheet_path, right_path=big_finance_b1.sheet_path)
        delta_parts = []
        with Pool(16) as p:
            delta_parts = p.map(func, sheets)
        delta = [x[0] for x in delta_parts if len(x) > 0]
        assert len(delta[0]["changes"]) == 1

    @pytest.mark.slow
    def test_hashes_for_evil_sheet(self, evil_sheet_a):
        start = time.time()
        hashes = evil_sheet_a.hashes("Sheet1")
        duration = time.time() - start
        print(f"hashes computed in {duration}")
        assert duration < 6.0

    @pytest.mark.slow
    def test_deltas_for_evil_sheet(self, session, fake_delving_user, evil_sheet_a, evil_sheet_b1, evil_sheet_b2):
        start = time.time()
        delta = evil_sheet_a.calculate_delta(evil_sheet_b1)
        duration = time.time() - start
        print(f"A-B delta computed in {duration}")
        start = time.time()
        delta = evil_sheet_a.calculate_delta(evil_sheet_b2)
        duration = time.time() - start
        print(f"A-C delta computed in {duration}")
        print("Delta_record_time")
        start = time.time()
        delta = prep_delta(session, fake_delving_user, evil_sheet_a, evil_sheet_b2)
        delta.calculate()
        duration = time.time() - start
        print(f"A-C delta computed and *SAVED* in {duration}")


def calc_one_sheet(sheet_name, left_path=None, right_path=None):
    left_wb = DelveWorkbook(left_path)
    right_wb = DelveWorkbook(right_path)
    delta = Delta()
    return delta.calculate_delta(left_wb, right_wb, only_sheet=sheet_name)
