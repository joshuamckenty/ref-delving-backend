import tempfile
from pathlib import Path

from openpyxl import load_workbook

from engine.change_report import ChangeReporter
from engine.delvewb import DelveWorkbook

changereport_linkback_url = 'https://app.delving.com'


def test_change_report_generation(single_cell_a, single_cell_b1):
    delta = single_cell_a.calculate_delta(single_cell_b1)
    change_reporter = ChangeReporter()
    with tempfile.TemporaryDirectory() as tmpdir:
        file_path = Path(tmpdir) / "change-report.xlsx"
        change_reporter.generate_change_report(delta, file_path, changereport_linkback_url)
        delvewb = DelveWorkbook(file_path)
        assert delvewb is not None


def test_change_report_escapes_values(change_report_complex_row_moves_a, change_report_complex_row_moves_b):
    delta = change_report_complex_row_moves_a.calculate_delta(change_report_complex_row_moves_b)
    change_reporter = ChangeReporter()
    with tempfile.TemporaryDirectory() as tmpdir:
        file_path = Path(tmpdir) / "change-report.xlsx"
        change_reporter.generate_change_report(delta, file_path, changereport_linkback_url)
        delvewb = DelveWorkbook(file_path)
        assert delvewb["Sheet1!cell://F5"].value == "new"


def test_change_report_template_and_header_values(change_report_complex_row_moves_a, change_report_complex_row_moves_b):
    delta = change_report_complex_row_moves_a.calculate_delta(change_report_complex_row_moves_b)
    change_reporter = ChangeReporter()
    template_path = Path(__file__).parents[2] / "change_report_template.xlsx"
    template = load_workbook(template_path)
    with tempfile.TemporaryDirectory() as tmpdir:
        file_path = Path(tmpdir) / "change-report.xlsx"
        changereport_linkback_url = 'https://app.delving.com'
        change_reporter.generate_change_report(delta, file_path, changereport_linkback_url)
        delvewb = DelveWorkbook(file_path)
        assert delvewb["Summary!cell://A1"].value == "Change Report"
        # assert delvewb["Summary!cell://E1"].hyperlink == changereport_linkback_url
        # assert delvewb["Sheet1!cell://E2"].value == "Header 1"


def test_change_report_shows_all_cells_within_a_row(row_with_single_change_a, row_with_single_change_b):
    delta = row_with_single_change_a.calculate_delta(row_with_single_change_b)
    change_reporter = ChangeReporter()

    with tempfile.TemporaryDirectory() as tmpdir:
        file_path = Path(tmpdir) / "change-report.xlsx"
        change_reporter.generate_change_report(delta, file_path, changereport_linkback_url)
        delvewb = DelveWorkbook(file_path)
        assert delvewb["Sheet1!cell://H3"].value == "file"


def test_change_report_shows_inserted_cells_in_correct_col(delete_far_out, delete_far_out_v2):
    delta = delete_far_out_v2.calculate_delta(delete_far_out)
    change_reporter = ChangeReporter()
    with tempfile.TemporaryDirectory() as tmpdir:
        file_path = Path(tmpdir) / "change-report.xlsx"
        change_reporter.generate_change_report(delta, file_path, changereport_linkback_url)
        delvewb = DelveWorkbook(file_path)
        assert delvewb["Sheet1!cell://A3"].value == 'INSERT'
        assert delvewb["Sheet1!cell://Q3"].value == "A cell in M to be deleted"


def test_change_report_shows_deleted_cells_in_correct_col(delete_far_out, delete_far_out_v2):
    delta = delete_far_out.calculate_delta(delete_far_out_v2)
    change_reporter = ChangeReporter()
    with tempfile.TemporaryDirectory() as tmpdir:
        file_path = Path(tmpdir) / "change-report.xlsx"
        change_reporter.generate_change_report(delta, file_path, changereport_linkback_url)
        delvewb = DelveWorkbook(file_path)
        assert delvewb["Sheet1!cell://A3"].value == 'DELETE'
        assert delvewb["Sheet1!cell://Q3"].value == "A cell in M to be deleted"


def test_change_report_shows_formula_as_string(simple_row_with_formula_a, simple_row_with_formula_b):
    delta = simple_row_with_formula_a.calculate_delta(simple_row_with_formula_b)
    change_reporter = ChangeReporter()
    with tempfile.TemporaryDirectory() as tmpdir:
        file_path = Path(tmpdir) / "change-report.xlsx"
        change_reporter.generate_change_report(delta, file_path, changereport_linkback_url)
        delvewb = DelveWorkbook(file_path)
        assert delvewb["Sheet1!cell://E3"].value == '=SUM(A1:A5)'
        assert delvewb["Sheet1!cell://E3"].data_type == 's'


def test_change_report_template_and_header_values_redux(change_report_complex_row_moves_a, change_report_complex_row_moves_b):
    delta = change_report_complex_row_moves_a.calculate_delta(change_report_complex_row_moves_b)
    change_reporter = ChangeReporter()
    with tempfile.TemporaryDirectory() as tmpdir:
        file_path = Path(tmpdir) / "change-report.xlsx"
        change_reporter.generate_change_report(delta, file_path, changereport_linkback_url)
        delvewb = DelveWorkbook(file_path)
        assert delvewb["Sheet1!cell://A6"].value == "CHANGED"
        assert delvewb["Sheet1!cell://L6"].value == 'done'
        assert delvewb["Sheet1!cell://L6"].border.outline is True
        assert delvewb["Sheet1!cell://L6"].font.bold is True
        assert delvewb["Sheet1!cell://A7"].value == "CHANGED"
        assert delvewb["Sheet1!cell://H7"].value == 'changed'
        assert delvewb["Sheet1!cell://H7"].border.outline is True
        assert delvewb["Sheet1!cell://H7"].font.bold is True


def test_change_report_shows_summary_changes(delete_far_out, delete_far_out_v2):
    delta = delete_far_out.calculate_delta(delete_far_out_v2)
    change_reporter = ChangeReporter()
    with tempfile.TemporaryDirectory() as tmpdir:
        file_path = Path(tmpdir) / "change-report.xlsx"
        change_reporter.generate_change_report(delta, file_path, changereport_linkback_url)
        delvewb = DelveWorkbook(file_path)
        assert delvewb["Summary!cell://A2"].value == '1/1'
        assert delvewb["Summary!cell://B2"].value == 'sheets changed'
        assert delvewb["Summary!cell://A3"].value == 'Summary of changes'
        assert delvewb["Summary!cell://B3"].value == '1 row deleted'
