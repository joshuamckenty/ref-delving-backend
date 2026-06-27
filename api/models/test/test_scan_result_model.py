from api.models.scan import WorkbookScanResult
from engine.wb_scanner import WorkbookScanner


class TestScanResult():

    def test_scan_result_model(self, session, calculator_french):
        # Create a scan result
        scan = WorkbookScanner(calculator_french.sheet_path).summary_scan()
        scan_result = WorkbookScanResult.from_scan(session, scan)

        # Check that it was created
        scan_result = WorkbookScanResult.get_by_file_hash(session, scan.file_hash)
        assert scan_result is not None
        assert scan_result.file_hash == scan.file_hash
        assert scan_result.filename == scan._wb_summary['metadata']['filename']
        assert scan_result.status == "summary"
        assert scan_result.scanner_version == scan.scanner_version
        assert scan_result.scan is not None

        # Check that it can be deleted
        scan_result.delete()
        scan_result.save()
        scan_result = WorkbookScanResult.get_by_file_hash(session, scan.file_hash)
        assert scan_result is None
