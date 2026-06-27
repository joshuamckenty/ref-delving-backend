from datetime import datetime, timedelta
from os import environ
from typing import TYPE_CHECKING, Optional

from pydantic import Field

from api.google import queue_google_task
from api.models import (SCAN_PROCESSING_TIMEOUT_SECONDS, StringableEnum,
                        utc_now, utc_now_str)
from api.models.base import GCP_DISPATCH_QUEUE_NAME, GraphModel
from engine.wb_scanner import SCANNER_VERSION, WorkbookScanner

if TYPE_CHECKING:
    from api.models.post import Post


def QUEUES_AVAILABLE():
    return environ.get("QUEUES_AVAILABLE", "False") == "True"


def SKIP_CALCS():
    return environ.get("SKIP_CALCS", "False") == "True"


class ScanStatus(StringableEnum):
    NOT_READY = "not_ready"
    SUMMARY_COMPLETE = "summary"
    PII_COMPLETE = "complete"
    QUEUED = "queued"
    DELETED = "deleted"
    ERROR = "error"


class ScanDepth(StringableEnum):
    SHALLOW = "shallow"
    DEEP = "deep"


class WorkbookScanResult(GraphModel):
    __base_label__ = "workbook_scan_result"
    __pk_field__ = "file_hash"
    __included__ = []
    file_hash: Optional[str] = Field(default=None)
    filename: Optional[str] = Field(description="filename of the file")
    original_filename: Optional[str] = Field(description="original user given filename")
    file_size: Optional[int] = Field(description="size of the file in bytes")
    mime_type: Optional[str] = Field(description="mime type of the file")
    file_ext: Optional[str] = Field(description="file suffix")

    # TODO: These should be edges, but for now we will just store the ids
    # as strings because it is easier and we can't conditionally hydrate —B
    folio_id: Optional[str] = Field(description="folio_id")
    post_id: Optional[str] = Field(description="post_id")

    status: str = Field(description="status of the scan", default="not_ready")
    scanner_version: int = Field(description="version of the scanner that performed the scan")
    date_scanned: Optional[str] = Field(description="date the scan was performed")
    date_queued: Optional[str] = Field(description="date the scan was queued")

    scan: Optional[dict] = Field(default=None)

    class Config:
        use_enum_values = True

    def is_obsolete(self):
        return self.scanner_version != SCANNER_VERSION

    def is_stuck_processing(self):

        if self.status != ScanStatus.QUEUED.value:
            return False

        if not self.date_queued:
            self.date_queued = utc_now_str()
            self.save()

        date_queued = datetime.fromisoformat(self.date_queued)
        time_since_last_attempt = utc_now() - date_queued

        will_retry_in = SCAN_PROCESSING_TIMEOUT_SECONDS - time_since_last_attempt.seconds
        is_stuck = time_since_last_attempt > timedelta(seconds=SCAN_PROCESSING_TIMEOUT_SECONDS)

        if is_stuck:
            print(f"Scan task is stuck for file hash '{self.file_hash}', exceeded {SCAN_PROCESSING_TIMEOUT_SECONDS}s")
        else:
            print(f"Scan task for file hash '{self.file_hash}' is taking a long time, will abort and retry in {will_retry_in}s")

        return is_stuck

    def delete(self):
        self._session.run("MATCH (n:workbook_scan_result {file_hash: $file_hash}) set n.status = 'deleted', n.marked_for_deletion = $utc_now_str",
                          file_hash=self.file_hash,
                          utc_now_str=utc_now_str())
        self.load()

    @classmethod
    def from_scan(cls, session, scan: WorkbookScanner):
        '''
        "metadata": self._wb_summary['metadata'].to_display(),
        "pii_report": self._pii_report,
        "sheets": jsonable_encoder(self._wb_summary['sheets']),
        "custom_properties": jsonable_encoder(self.custom_properties),
        "date_scanned": utc_now_str(),
        "filename": override_filename or self._wb_summary['metadata']['filename'],
        "mime_type": self._wb_summary['metadata']['mime_type'],
        '''

        scan_dict = scan.dict(include_raw=True)
        scan_status = ScanStatus.NOT_READY.value
        if 'summary' in scan.scan_types:
            scan_status = ScanStatus.SUMMARY_COMPLETE.value
            if 'pii' in scan.scan_types:
                scan_status = ScanStatus.PII_COMPLETE.value

        result = cls(session=session, **{
            "file_hash": scan.file_hash,
            "filename": scan_dict['filename'],
            "original_filename": scan_dict['raw_metadata']['original_filename'],
            "mime_type": scan_dict['mime_type'],
            "file_ext": scan_dict['raw_metadata']['ext'],
            "file_size": scan_dict['raw_metadata']['file_size'],
            "date_scanned": scan_dict['date_scanned'],
            "status": scan_status,
            "scanner_version": scan.scanner_version,
        })
        result.scan = scan_dict
        result.save()
        return result

    @classmethod
    def get_by_file_hash(cls, session, file_hash: str):
        return cls.get_by(session, file_hash=file_hash)

    @classmethod
    def get_or_create_by_file_hash(cls, session, file_hash: str, **kwargs):
        result = cls.get_by_file_hash(session, file_hash)
        if not result:
            result = cls(session=session, **{
                "file_hash": file_hash,
                "status": ScanStatus.NOT_READY.value,
                "scanner_version": -1,
                **kwargs
            })
            result.save()
        return result

    @classmethod
    def scan_or_queue_for_post(cls, post: 'Post', scan_depth: ScanDepth):
        if not QUEUES_AVAILABLE():
            return cls.fetch_and_scan_file_for_post(post, scan_depth=scan_depth)
        result = cls.get_or_create_by_file_hash(post._session, post.raw_hash)
        if not SKIP_CALCS():
            result._queue_task()
        return result

    def _queue_task(self):
        self.date_queued = utc_now_str()
        self.status = ScanStatus.QUEUED.value
        task_name = f"scan-{self.file_hash}-{SCANNER_VERSION}"
        process_path = f"/task/scan/file-hash/{self.file_hash}"
        queue_name = GCP_DISPATCH_QUEUE_NAME
        print(f"Queueing workbook scan for file hash {self.file_hash} (scanner version {SCANNER_VERSION}, process path {process_path})")
        queue_google_task(task_name, process_path, queue_name)
        self.save()

    @classmethod
    def fetch_and_scan_file_for_post(
            cls,
            post: 'Post',
            scan_depth: ScanDepth = ScanDepth.SHALLOW,
            override_filename: Optional[str] = None,
            include_raw: bool = False):
        with post._fetch_file_from_storage(post.raw_blob_name) as (local_file_path, mime_type, _):
            scan = WorkbookScanner(
                str(local_file_path),
                override_filename=override_filename or post.filename,
                include_raw=include_raw,
                mime_type=mime_type)
            if scan_depth == ScanDepth.SHALLOW:
                scan.summary_scan()
            else:
                scan.complete_scan()
            return cls.from_scan(post._session, scan)  # no need to save here again, from_scan does it
