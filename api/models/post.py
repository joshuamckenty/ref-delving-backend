import enum
import mimetypes
import os
import shutil
import tempfile
from contextlib import contextmanager
from datetime import timedelta
from functools import cached_property
from os import environ
from pathlib import Path
from typing import Generator, List, Optional, Union
from zipfile import BadZipFile

import sentry_sdk
from google import auth
from google.api_core.exceptions import NotFound
from google.auth.transport import requests
from google.cloud import exceptions
from google.cloud.storage import Blob
from pydantic import Field
from slugify import slugify

from api.comms import webhook_announce
from api.google import queue_google_task
from api.models import generate_id, storage_client_factory
from api.models.audit import AuditLogEntry
from api.models.base import GCP_DISPATCH_QUEUE_NAME, GraphEdge, GraphModel
from api.models.edges import OwnerInboundEdge
from api.models.scan import ScanDepth, ScanStatus, WorkbookScanResult
from api.utils import hash_file, hash_file_at_path
from engine import DelveWorkbook
from engine.literals import MIME_TYPE_CSV, MIME_TYPE_XLSX, FileTypeNotSupported
from engine.utils import (detect_mime_type_from_file_content,
                          ensure_valid_file_extension, file_ext_for_mime_type,
                          guess_mime_type_from_filename)
from engine.wb_scanner import WorkbookScanner

DEFAULT_FILE_EXTENSION = ".xlsx"
POST_NOT_FOUND_EXCEPTION_MESSAGE = "Post not found."
POST_STATUS_ACCEPTED = "accepted"
POST_STATUS_PENDING = "pending"
POST_STATUS_ARCHIVED = "archived"


class FileStatus(str, enum.Enum):
    UPLOAD_PENDING = "upload_pending"
    PROCESSING_COMPLETE = "complete"
    ERROR = "error"


class WorkbookMissingException(Exception):
    pass


class PostFileNotProcessedException(Exception):
    pass


class PostNotFoundException(Exception):
    pass


class PostFileTooLarge(Exception):
    pass


def generate_filename(userid, orig_filename, file_hash):
    return f"{userid}-{file_hash}-{orig_filename}"


def bucket_name_for_user(userid, orgid="default"):
    return slugify(
        f"delving-{userid}-{orgid}").replace("google", "foogle")


def get_bucket(bucket_name):
    try:
        bucket = storage_client_factory().get_bucket(bucket_name)
    except exceptions.NotFound:
        bucket = storage_client_factory().create_bucket(bucket_name)
        if not environ.get('STORAGE_EMULATOR_HOST'):
            bucket.cors = [
                {
                    "origin": ["*"],
                    "responseHeader": [
                        "Content-Type",
                        "x-goog-resumable"],
                    "method": ['PUT', 'POST'],
                    "maxAgeSeconds": 3600
                }
            ]
            bucket.patch()
    return bucket


class Post(GraphModel):
    __base_label__ = "post"
    __pk_field__ = "post_id"
    __included__ = ["username", "owner_picture"]
    post_id: str = Field(default_factory=generate_id)
    ancestor_post_id: str = Field(default=None)
    bucket_name: Optional[str] = Field(default="catchall")
    filename: str = Field(description="original user given filename")

    hash: str = Field(description="hash of the originally uploaded file")
    file_size: Optional[float] = Field(default=1.0, description="size of file in bytes")
    blob_name: Optional[str] = Field(default=None, description="filename of the file the user uploaded in the users bucket")
    owner_rels: Optional[List[OwnerInboundEdge]] = Field(exclude=True, repr=False)

    file_status: str = Field(default=FileStatus.UPLOAD_PENDING.value, description="current status of processing of underlying file")
    processed_hash: Optional[str] = Field(default=None, description="full hash of processed file")
    processed_blob_name: Optional[str] = Field(default=None, description="filename of the processed file in user's bucket")
    sheets: Optional[List] = Field(default=[], description="list of sheets and their metadata")

    class Config:
        allow_population_by_field_name = True
        arbitrary_types_allowed = True
        keep_untouched = (cached_property, )
        use_enum_values = True

    @property
    def raw_hash(self):
        return self.hash

    @property
    def raw_blob_name(self):
        return self.blob_name

    @property
    def processed_filename(self):
        """Captures coercion of file extensions"""
        return Path(self.filename).with_suffix(self.processed_extension)

    @property
    def processed_extension(self):
        extension = Path(self.filename).suffix
        match extension:
            case ".xlsx" | ".xlsm":
                return extension
            case ".csv":
                return ".xlsx"
        return None

    @property
    def processed_blob_filename(self):
        """Captures coercion of file extensions"""
        if not self.processed_blob_name or not self.processed_extension:
            return None
        return Path(self.processed_blob_name).with_suffix(self.processed_extension)

    @property
    def owner(self):
        from api.models.folio import Folio  # noqa
        from api.models.user import User  # noqa
        if self.owner_rels:
            for owner in self.owner_rels:
                if isinstance(owner.subject, User):
                    owner.subject.ensure_loaded()
                    return owner.subject
        print("Post has no hydrated owner_rels")

    def folios(self):
        from api.models.folio import Folio  # noqa
        folios = []
        if self.owner_rels:
            for owner in self.owner_rels:
                if isinstance(owner.subject, Folio):
                    folio = owner.subject
                    folios.append(folio)
        return folios

    @property
    def username(self):
        return self.owner and self.owner.username or None

    @property
    def owner_picture(self):
        return self.owner and self.owner.picture or None

    @contextmanager
    def fetch_workbook(self):
        workbook = None
        with tempfile.TemporaryDirectory() as tmpdirname:
            file_path = self.fetch_processed_file(tmpdirname)
            workbook = DelveWorkbook(file_path)
            yield workbook

    def fetch_processed_file(self, tmpdirname):
        if not self.processed_blob_name:
            print(f"No processed blob name, can't return processed file for post {self.post_id}")
            raise PostFileNotProcessedException()
        bucket_obj = get_bucket(self.bucket_name)
        blob = bucket_obj.blob(self.processed_blob_name)
        local_file_path = Path(tmpdirname) / f"{self.processed_blob_filename}"
        try:
            blob.download_to_filename(local_file_path)
        except exceptions.NotFound as e:
            print(f"ERROR: File not found for post {self.post_id} file {self.processed_blob_name} in bucket {self.bucket_name}")
            print(f"File status is {self.file_status}")
            raise e
        return local_file_path

    def generate_file_download_url(self, subtype):
        blob_name = None
        match subtype:
            case "original":
                blob_name = self.raw_blob_name
            case "processed":
                if self.file_status != FileStatus.PROCESSING_COMPLETE or self.processed_blob_name is None:
                    raise PostFileNotProcessedException(f"Post: {self.post_id} not processed. Status:{self.file_status}")
                blob_name = self.processed_blob_name
            case _:
                raise Exception(f"Subtype {subtype} is currently unsupported.")
        try:
            credentials, project_id = auth.default()
            r = requests.Request()
            credentials.refresh(r)
            bucket = get_bucket(self.bucket_name)

            blob = bucket.blob(blob_name)
            service_account_email = environ["GCP_SERVICEACCOUNT"]
            if hasattr(credentials, "service_account_email"):
                service_account_email = credentials.service_account_email
            url = blob.generate_signed_url(
                version="v4",
                expiration=timedelta(minutes=60),
                method="GET",
                service_account_email=service_account_email,
                access_token=credentials.token
            )
            return url
        except Exception as e:  # noqa
            return "https://app.delving.com/static/storage-connection-missing-probably-local-env.xlsx"

    @classmethod
    def get_by(self, *args, **kwargs):
        post = super().get_by(*args, **kwargs)
        if not post:
            raise PostNotFoundException(POST_NOT_FOUND_EXCEPTION_MESSAGE)
        return post

    @classmethod
    def create_pending_post(cls, session, creating_user, filename, hash):
        post = Post(session=session, hash=hash, filename=filename, bucket_name=bucket_name_for_user(creating_user.user_id), blob_name=hash)
        post.save()
        creating_user.claim_post(post)
        webhook_name = creating_user.username or creating_user.email
        webhook_announce(webhook_name, creating_user.email, "New post created")
        return post

    @classmethod
    def create_post_from_file(cls, session, file_object, filename, user):
        file_hash = hash_file(file_object.read())
        matching_posts = super().get_all_by(session=session, hash=file_hash)
        if matching_posts:
            post = cls.create_post_from_post(session, matching_posts[0], user)
            post.filename = filename
            post.save()
            return post
        file_object.seek(0, os.SEEK_END)
        file_size = file_object.tell()
        file_object.seek(0)
        blob_name = generate_filename(user.user_id, filename, file_hash)
        users_bucket_name = bucket_name_for_user(user.user_id)
        bucket_obj = get_bucket(users_bucket_name)

        new_blob = bucket_obj.blob(blob_name)
        content_type = guess_mime_type_from_filename(filename)
        new_blob.upload_from_file(file_object, content_type=content_type, num_retries=10)
        new_blob.content_disposition = f"attachment; filename=\"{filename}\""
        new_blob.patch()

        post = cls(session=session, bucket_name=users_bucket_name, hash=file_hash,
                   filename=filename, blob_name=blob_name, file_size=file_size)
        post.process_raw_file()
        post.save()
        user.claim_post(post)
        post.load()
        return post

    @classmethod
    def create_post_from_post(cls, session, original_post, user, skip_usage=False):
        post_params = {k: original_post.__getattribute__(k) for k in
                       ['ancestor_post_id', 'bucket_name', 'filename', 'file_size', 'hash', 'blob_name',
                       'file_status', 'processed_hash', 'processed_blob_name', 'sheets']}
        post_copy = Post(session=session, **post_params)
        post_copy.save()
        user.claim_post(post_copy, skip_usage)
        return post_copy

    @property
    def sheet_properties(self):
        return self.sheets

    @contextmanager
    def _fetch_file_from_storage(self, blob_name) -> Generator[Path, Optional[str], Optional[Blob]]:
        with tempfile.TemporaryDirectory() as tmpdirname:
            bucket_obj = get_bucket(self.bucket_name)
            blob = bucket_obj.get_blob(blob_name)

            if not blob or not blob.exists():
                raise NotFound(f"Blob {blob_name} does not exist in bucket {bucket_obj.name}")
            file_extension = None
            if blob.content_disposition:
                file_extension = "." + blob.content_disposition.split('.')[-1].split('"')[0]
            mime_type: Optional[str] = blob.content_type

            filename = ensure_valid_file_extension(Path(blob_name), file_extension or '.xlsx')
            local_file_path = Path(tmpdirname) / f"{filename}"
            if blob.size > int(environ["MAXIMUM_WORKBOOK_FILE_SIZE_BYTES"]):
                raise PostFileTooLarge(f"File size exceeds maximum allowed {environ['MAXIMUM_WORKBOOK_FILE_SIZE_BYTES']}")

            blob.download_to_filename(local_file_path)
            yield local_file_path, mime_type, blob
            Path(local_file_path).unlink(missing_ok=True)

    # DUPLICATE of method in delta_record.py
    def _send_local_file_to_storage(self, blob_name, local_file_path, target_filename=None):
        filename = target_filename or self.filename
        local_mime_type = mimetypes.guess_type(local_file_path)
        filename_mime_type = mimetypes.guess_type(filename)
        content_type = local_mime_type[0] if local_mime_type else filename_mime_type[0] if filename_mime_type else None
        bucket_obj = get_bucket(self.bucket_name)
        new_blob = bucket_obj.blob(blob_name)
        with open(local_file_path, 'rb') as file_object:
            new_blob.upload_from_file(file_object, content_type=content_type, num_retries=10)
        new_blob.content_disposition = f"attachment; filename=\"{filename}\""
        new_blob.patch()

    def process_raw_file(self, skip_scan=False):
        raw_filename = self.raw_blob_name
        if self.file_status != FileStatus.UPLOAD_PENDING.value:
            return
        if raw_filename is None:
            raw_filename = generate_filename(self.owner.user_id, self.filename, self.hash)

        try:
            with self._fetch_file_from_storage(raw_filename) as (local_file_path, mime_type, blob):
                if not skip_scan:
                    try:
                        self._scan_raw_file(self.filename, local_file_path, mime_type)
                    except (BadZipFile, UnicodeDecodeError):
                        local_file_path, mime_type = self._attempt_to_correct_file_type(local_file_path, mime_type, blob)
                self._create_and_store_processed_file(local_file_path)

        except NotFound as e:  # GOOGLE_STORAGE_EXCEPTION:
            print(f"Got a 404 when trying to process post {self.post_id}")
            self.file_status = FileStatus.ERROR.value
            self.save()

    def _scan_raw_file(self, raw_filename, local_file_path, mime_type, scan_depth: ScanDepth = ScanDepth.SHALLOW):
        workbook_scan = WorkbookScanResult.get_or_create_by_file_hash(self._session, self.raw_hash, mime_type=mime_type)

        try:
            if not workbook_scan or workbook_scan.is_obsolete():
                scan = WorkbookScanner(
                    str(local_file_path),
                    override_filename=raw_filename,
                    include_raw=True)
                if scan_depth == ScanDepth.SHALLOW:
                    scan.summary_scan()
                else:
                    scan.complete_scan()
                result = WorkbookScanResult.from_scan(self._session, scan)
                if result.status not in [ScanStatus.PII_COMPLETE.value, ScanStatus.SUMMARY_COMPLETE.value]:
                    raise Exception(f"Scan of file hash {self.hash} did not complete, status is {result.status}")

        except FileTypeNotSupported as e:
            self.file_status = FileStatus.ERROR.value
            self.save()
            pass

        except Exception as e:
            self.file_status = FileStatus.ERROR.value
            self.save()
            raise e

    def _attempt_to_correct_file_type(self, local_file_path: Union[str, Path], mime_type: Optional[str], blob: Blob):
        sentry_sdk.capture_message(
            f"Bad zip file error when scanning '{self.filename}' with hash {self.hash} (likely corrupt file or wrong file type in blob)")
        actual_mime_type, actual_ext = detect_mime_type_from_file_content(local_file_path)

        print(f"""Detected a content type mismatch when scanning a fetched file:\n\
\t - file: {local_file_path}\n\
\t - hash: {self.hash}\n\
\t - blob_path: {blob.path}\n\
\t - naive_mime_type: {mime_type}\n\
\t - actual_mime_type: {actual_mime_type}\n\
This likely means either the file is corrupt or its blob is stored with the wrong content type. Correcting local temp file...""")

        mime_matches = mime_type == actual_mime_type
        ext_matches = Path(self.filename).suffix == actual_ext

        if not mime_matches or not ext_matches:
            new_file_path = ensure_valid_file_extension(local_file_path, actual_ext)
            shutil.move(local_file_path, new_file_path)
            local_file_path = new_file_path

        return local_file_path, actual_mime_type

    def _create_and_store_processed_file(self, local_file_path):
        delvewb = DelveWorkbook(local_file_path, writeable=True)
        self.sheets = delvewb.compute_sheet_properties()
        self.ancestor_post_id = delvewb.get_post_id_metadata()
        delvewb.set_post_id_metadata(self.post_id)
        processed_file_path = ensure_valid_file_extension(local_file_path, self.processed_extension)
        delvewb.save(processed_file_path)
        del delvewb

        self.processed_hash = hash_file_at_path(processed_file_path)
        self.processed_blob_name = self.processed_hash
        self._send_local_file_to_storage(self.processed_hash, processed_file_path, target_filename=self.processed_filename)
        self.file_status = FileStatus.PROCESSING_COMPLETE.value
        self.save()
        if environ.get("QUEUES_AVAILABLE", "False") == "True":
            self.queue_computation_of_anticipated_deltas()
        print(f"... Completed file processing for post: {self.post_id} processed_hash: {self.processed_hash}")

    def queue_file_processing(self):
        task_name = f"post-file-process-{self.post_id}"
        process_path = f"/task/process-post?post_id={self.post_id}"
        queue_name = GCP_DISPATCH_QUEUE_NAME
        queue_google_task(task_name, process_path, queue_name)

    def queue_computation_of_anticipated_deltas(self):
        from api.models.delta_record import DeltaRecord  # noqa
        parent_folios = self.folios()
        for folio in parent_folios:
            if len(folio.posts) > 0 and self.post_id == folio.posts[-1].post_id:
                if len(folio.posts) > 1:
                    print(f"queuing delta for left:{folio.posts[-2].post_id} and right (self):{self.post_id}")
                    delta = DeltaRecord.get_or_create_by_post_ids(self._session, folio.posts[-2].post_id, self.post_id)
                    delta.maybe_attempt_computation()
                for pending_post in folio.pending_posts:
                    print(f"queuing delta for left (self):{self.post_id} and right:{pending_post.post_id}")
                    delta = DeltaRecord.get_or_create_by_post_ids(self._session, self.post_id, pending_post.post_id)
                    delta.maybe_attempt_computation()


class FolioPostEdge(GraphEdge):
    __base_label__ = "OWNS"
    date_added: Optional[str]
    provenance: str
    pos: Optional[str] = Field(default=None, description="sort order of the post in the folio. only relevant for accepted posts")
    status: Optional[str] = Field(default=POST_STATUS_ACCEPTED,
                                  description="allows us to have pending posts from contributors or the owner")
    message: Optional[str] = Field(default=None, description="simple message to describe post")
    audit_log: List[dict] = Field(default=[], description="audit log of changes to the folio-post edge")


class FolioPost(Post, FolioPostEdge):
    _skip_registry = True
