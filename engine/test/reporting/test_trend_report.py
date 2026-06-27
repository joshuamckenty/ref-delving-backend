
# Needs key columns
# First, guarantee the key column exists in each version

import tempfile
from pathlib import Path

from engine.delvewb import DelveWorkbook
from engine.trend_report import TrendReporter


def test_trend_report_generation(book1, book2):
    posts = [book1, book2]
    linkback_url = "https://app.delving.com"
    trend_reporter = TrendReporter()
    with tempfile.TemporaryDirectory() as tmpdir:
        file_path = Path(tmpdir) / "trend-report.xlsx"
        trend_reporter.generate(posts, file_path, linkback_url)
        trendweb = DelveWorkbook(file_path)
        assert trendweb is not None
        tabcount = sum([len(x.wb.sheetnames) for x in posts])
        assert len(trendweb.wb.sheetnames) == tabcount + 1
