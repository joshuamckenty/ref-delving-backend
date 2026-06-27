import copy
import json
import math
import os
import re
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from enum import Enum
from functools import reduce
from os import environ
from pathlib import Path
from typing import List, Optional, Union

from google import auth
from google.api_core.exceptions import NotFound
from google.auth.transport.requests import Request
from pydantic import Field, PrivateAttr

from api.comms import send_new_version_email
from api.google import queue_google_task
from api.models import utc_now, utc_now_str
from api.models.audit import AuditLogEntry
from api.models.base import GCP_DISPATCH_QUEUE_NAME, GraphModel
from api.models.collaborator import COLLABORATOR_STATUS
from api.models.edges import LeftEdge, RightEdge
from api.utils import short_datetime
from engine.cell_change import CELL_CHANGE_TYPE, CELL_TYPE
from engine.change_report import ChangeReporter
from engine.clean_copy import CleanCopy
from engine.delta import ROW_CHANGE_TYPE, Delta
from engine.delvewb import ENGINE_VERSION
from engine.literals import MIME_TYPE_XLSX

from . import DELTA_PROCESSING_TIMEOUT_SECONDS, get_graph_client
from .post import (DEFAULT_FILE_EXTENSION, Post, PostFileNotProcessedException,
                   PostFileTooLarge, get_bucket)


class DELTA_STATUS(Enum):
    NEW = "new"
    WAITING_FOR_POSTS = "waiting_for_posts"
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETE = "complete"
    TOO_BIG = "too_big"
#    FAILED = "failed" not yet supported. -ccm


CHANGES_BATCH_SIZE = 1000
MAX_CHANGESET_SIZE = 1000000  # changes
DELTA_NOT_FOUND_EXCEPTION_MESSAGE = "This delta does not exist."
POST_NOT_EXISTS_EXCEPTION_MESSAGE = "This post does not exist."
DELTA_NOT_COMPUTED = -1


def iso_serializer(o):
    if isinstance(o, (datetime.date, datetime.datetime)):
        return o.isoformat()


def col2num(col):
    return reduce(lambda x, y: x * 26 + y, [ord(c.upper()) - ord("A") + 1 for c in col])


def collate_sheets(left_sheet_list, right_sheet_list):
    sheet_list = []
    while left_sheet_list or right_sheet_list:
        left_name = None
        right_name = None
        if left_sheet_list:
            left_name = left_sheet_list.pop(0)
        if left_name and left_name not in right_sheet_list and left_name not in sheet_list:
            sheet_list.append(left_name)
            continue
        if right_sheet_list:
            right_name = right_sheet_list.pop(0)
        if right_name and right_name not in sheet_list:
            sheet_list.append(right_name)
    return sheet_list


class DeltaNotFoundException(Exception):
    pass


class DeltaStuckProcessingException(Exception):
    pass


class DeltaGetOrCreateException(Exception):
    pass


class DeltaNotReadyException(Exception):
    pass


class DeltaRecord(GraphModel):
    __pk_field__ = 'delta_id'
    __base_label__ = 'delta'
    __included__ = ['summary', 'left_post', 'right_post', 'estimated_time_remaining', 'changesets']
    status: str = Field(default=DELTA_STATUS.NEW.value)
    summaries: Optional[List] = None
    left_post_rel: Optional[LeftEdge] = Field(repr=False, exclude=True)
    right_post_rel: Optional[RightEdge] = Field(repr=False, exclude=True)
    delta_id: Optional[str] = Field(default=None)
    _changesets: Optional[any] = PrivateAttr([])
    engine_version: Optional[int] = Field(default=DELTA_NOT_COMPUTED)
    status_log: List[Union[List[Union[str, None]], AuditLogEntry]] = Field(default=[], description="status log of changes to the delta")
    date_created: Optional[str] = Field(default=None)
    date_modified: Optional[str] = Field(default=None)

    @property
    def left_post(self) -> Post:
        return self.left_post_rel and self.left_post_rel.object or None

    @property
    def right_post(self) -> Post:
        return self.right_post_rel and self.right_post_rel.object or None

    @property
    def changesets(self):
        return self._changesets

    def fetch_row_changes_for_sheet(self, sheetname):
        results_for_sheets = self._session.execute_read(
            self._fetch_changesets, self.delta_id
        )
        for sheet_info in results_for_sheets:
            if sheet_info[0] == sheetname and sheet_info[1] == "changed":
                if sheet_info[2] is not None:
                    return json.loads(sheet_info[2])
        return {}

    @property
    def summary(self) -> dict:
        return {
            "delta_id": self.delta_id,
            "engine_version": self.engine_version,
            "summaries": self.summaries,
            "status": self.status
        }

    def estimated_time(self) -> float:
        """Returns seconds estimated to process posts and compute delta"""
        if not self.left_post or not self.right_post:
            return 100.0

        byte_product = (self.left_post.file_size / 1000) * (self.right_post.file_size / 1000)
        # Estimate of pair of 10Kb files in 10 seconds
        return (byte_product / 10) + 15

    @property
    def estimated_time_remaining(self) -> float:
        elapsed = utc_now().timestamp() - datetime.fromisoformat(self.date_created).timestamp()
        return self.estimated_time() - elapsed

    @classmethod
    def get_or_create_by_post_ids(cls, session, left_post_id: str, right_post_id: str):

        if not left_post_id or not right_post_id:
            raise DeltaGetOrCreateException(f"Missing post id(s) when trying to get delta - l: {left_post_id} r: {right_post_id}")

        query = "MATCH (rp:post {post_id: $right_post_id})<-[rr:RIGHT]-(x:delta)-[lr:LEFT]->(lp:post {post_id: $left_post_id})"
        query += cls._build_query_edges()
        query += cls._build_query_order_by()
        params = {'right_post_id': right_post_id, 'left_post_id': left_post_id}
        records = session.execute_read(cls._get_by_custom_query, query, params)
        deltas = cls._instances_from_records(session, records, False)

        if len(deltas) > 1:
            raise Exception(f'Found multiple deltas for posts: {left_post_id}, {right_post_id}')
        if len(deltas) == 1:
            return deltas[0]
        return cls._create_delta(session, left_post_id, right_post_id)

    @classmethod
    def _create_delta(cls, session, left_post_id: str, right_post_id: str):

        if not left_post_id or not right_post_id:
            raise DeltaGetOrCreateException(f"Missing post id(s) when trying to create delta - l: {left_post_id} r: {right_post_id}")

        delta_id = f"{left_post_id}_{right_post_id}"
        delta = cls(session=session, delta_id=delta_id)
        left_post = Post.get_by(session, post_id=left_post_id)
        right_post = Post.get_by(session, post_id=right_post_id)
        delta.left_post_rel = LeftEdge(session=session, object=left_post)
        delta.right_post_rel = RightEdge(session=session, object=right_post)
        if not delta.date_created:
            delta.date_created = utc_now_str()
        if not delta.date_modified:
            delta.date_modified = delta.date_created
        delta.save()
        return delta

    @classmethod
    def _get_by_custom_query(cls, tx, query, params):
        result = tx.run(query, **params)
        objects = []
        for record in result:
            objects.append(record)
        return objects

    @classmethod
    def _fetch_changesets(cls, tx, delta_id):
        result = tx.run(
            "MATCH (delta { delta_id: $delta_id } )\
                        -[:CONTAINS]->(c:changeset) \
                        return c.target as target, c.action as action, c.row_changes as row_changes",
            delta_id=delta_id,
        )
        return [row for row in result]

    def calc_summaries(self):
        summary = {}

        for changeset in self._changesets:
            sheet_name = changeset["target"]
            action = changeset["action"]
            raw_sum = changeset["summary"]

            change_count_summary = {}
            for change_type in CELL_CHANGE_TYPE:
                for cell_type in CELL_TYPE:
                    change_count = raw_sum["cell_changes"][cell_type.value][change_type.value]
                    if change_count > 0:
                        if change_type.value not in change_count_summary:
                            change_count_summary[change_type.value] = {"cell": {}}
                        change_count_summary[change_type.value]["cell"].update({cell_type.value: change_count})

            for change_type in ROW_CHANGE_TYPE:
                change_count = raw_sum["row_changes"][change_type.value]
                if change_count > 0:
                    if change_type.value not in change_count_summary:
                        change_count_summary[change_type.value] = {}
                    change_count_summary[change_type.value]["rows"] = change_count

            summary[sheet_name] = {  # NB this is leaking engine struture into the api. :-(  -ccm
                "target": sheet_name,
                "action": action,
                "rows": raw_sum["changed_rows"],
                "cols": raw_sum["changed_cols"],
                "context_rows": raw_sum["all_rows"],  # our pagination is looking here. -ccm PRAGMA non-breaking api change
                "context_cols": raw_sum["all_cols"],  # our col display wants all_cols here. -ccm PRAGMA non-breaking api change
                "max_rows": raw_sum["max_rows"],  # FIXME: remove after adding 'last_data_row' in post sheet metatdata
                "summary": change_count_summary
            }

        left_sheet_list = [x["target"] for x in self.left_post.sheets]
        right_sheet_list = [x["target"] for x in self.right_post.sheets]
        sheet_list = collate_sheets(left_sheet_list, right_sheet_list)
        for x in sheet_list:
            if x not in summary:
                summary[x] = {  # NB this is leaking engine structure into the API. -ccm
                    "target": x,
                    "action": 'unchanged',
                    "rows": [],
                    "cols": [],
                    "context_rows": [],
                    "context_cols": [],
                    "summary": {},
                }
        return [summary[x] for x in sheet_list]

    def load_changesets(self, changeset_target=None):
        changesets = []
        changeset_result = self._session.execute_read(
            self._fetch_changesets, self.delta_id
        )
        for cset in [
            x
            for x in changeset_result
            if not changeset_target or x["target"] == changeset_target
        ]:
            changeset = self._load_changeset_from_blob(cset["target"])
            changesets.append(changeset)
        self._changesets = changesets

    def load_changeset_cells(self, changeset_target, requested_rows):
        changeset = self._load_changeset_from_blob(changeset_target, requested_rows)
        keys = []
        for change_key in changeset["changes"].keys():
            if changeset["changes"][change_key]["key"] not in requested_rows:
                keys.append(change_key)
        for change_key in keys:
            del changeset["changes"][change_key]

        context_keys = []
        for context_key in changeset["context"].keys():
            if changeset["context"][context_key]["key"] not in requested_rows:
                context_keys.append(context_key)
        for context_key in context_keys:
            del changeset["context"][context_key]
        return changeset

    @classmethod
    def _store_delta(cls, tx, delta_id, status, left_post_id, right_post_id):
        result = tx.run(
            "MERGE (d:delta { delta_id: $delta_id }) \
            SET d.status = $status \
            MERGE (l:post { post_id: $left_post_id }) \
            MERGE (r:post { post_id: $right_post_id }) \
            MERGE (d)-[:LEFT]->(l) \
            MERGE (d)-[:RIGHT]->(r)",
            delta_id=delta_id,
            status=status,
            left_post_id=left_post_id,
            right_post_id=right_post_id,
        )
        return [row for row in result]

    def save(self):
        too_big = False
        for changeset in self._changesets:
            if len(changeset["changes"]) > MAX_CHANGESET_SIZE:
                too_big = True
                break
        if too_big:
            self.status = "too_big"
            self._changesets = []

        # Gotta save the blobs before we mark the status updated, otherwise we have a race condition...
        for changeset in self._changesets:
            self.save_changeset(changeset)
        super().save()

    def change_report_blob_name(self):
        return f"{self.delta_id}_{ENGINE_VERSION}"

    def generate_and_store_change_report(self):
        if self.status != DELTA_STATUS.COMPLETE.value:
            raise Exception(f"Cannot generate a report. Delta {self.delta_id} is {self.status}")
        if not self.posts_are_ready():
            self.update_status(DELTA_STATUS, "generate_report called, but posts are not ready")
            raise PostFileNotProcessedException("left or right post has empty sheets")

        with tempfile.TemporaryDirectory() as tmpdir:
            file_path = Path(tmpdir) / "change-report.xlsx"
            change_reporter = ChangeReporter()
            change_reporter.generate_change_report(self.changesets, file_path, self.change_report_linkback_url())
            self._send_local_file_to_storage(self.change_report_blob_name(), file_path)

    def change_report_linkback_url(self):
        username = self.right_post.username
        base = environ.get("APP_BASE_URL", None)
        if not base or not username:
            return ""
        return f"{base}/{username}?utm_medium=change-report"

    def _save_changeset_to_blob(self, changeset):
        # JMC: TODO - Make this exit early if the blob already exists
        bucket_obj = get_bucket(self.right_post.bucket_name)
        blob_name = f"delta-{self.delta_id}-{changeset['target']}.json"
        blob = bucket_obj.blob(blob_name)
        blob.upload_from_string(json.dumps(changeset))

        changes = changeset.pop("changes", {})
        context = changeset.pop("context", {})
        page = 1
        while (changes or context):
            (page_changes, page_context) = self.cull_to_page(changes, context, page)
            page_changeset = changeset
            page_changeset["changes"] = page_changes
            page_changeset["context"] = page_context
            blob_name = f"delta-{self.delta_id}-{changeset['target']}-page{page}.json"
            blob = bucket_obj.blob(blob_name)
            blob.upload_from_string(json.dumps(page_changeset))
            page += 1

    def cull_to_page(self, changes, context, page=1):
        prefix = page - 1
        if prefix == 0:
            prefix = ""
        regex = fr'^cell://(\D+){prefix}\d$'
        pattern = re.compile(regex)

        page_changes = {}
        page_context = {}
        change_keys = {key for key in changes.keys() if pattern.match(key)}
        {page_changes.update({key: changes.pop(key)}) for key in change_keys}
        context_keys = {key for key in context.keys() if pattern.match(key)}
        {page_context.update({key: context.pop(key)}) for key in context_keys}
        return (page_changes, page_context)

    def _load_changeset_from_blob(self, changeset_name, requested_rows=None):
        bucket_obj = get_bucket(self.right_post.bucket_name)
        if not requested_rows:
            blob_name = f"delta-{self.delta_id}-{changeset_name}.json"
            blob = bucket_obj.blob(blob_name)
            return json.loads(blob.download_as_bytes())
        changeset = {}
        largest_page = 0
        for row in requested_rows:
            if row >= largest_page * 10:
                largest_page = math.floor(row / 10) + 1
                blob_name = f"delta-{self.delta_id}-{changeset_name}-page{largest_page}.json"
                blob = bucket_obj.blob(blob_name)
                next_changeset = json.loads(blob.download_as_bytes())
                if not changeset:
                    changeset = next_changeset
                else:
                    {changeset[section].update(next_changeset[section]) for section in ["changes", "context"]}
        return changeset

    # DUPLICATE of method in Post.

    def _send_local_file_to_storage(self, blob_name, local_file_path):
        with open(local_file_path, 'rb') as file_object:
            bucket_obj = get_bucket(self.right_post.bucket_name)
            new_blob = bucket_obj.blob(blob_name)
            new_blob.content_disposition = "attachment; filename=\"change-report.xlsx\""
            new_blob.upload_from_file(file_object, content_type=MIME_TYPE_XLSX, num_retries=10)

    # DUPLICATE of method in Post.
    @contextmanager
    def _fetch_file_from_storage(self, blob_name):
        with tempfile.TemporaryDirectory() as tmpdirname:
            local_file_path = Path(tmpdirname) / f"{blob_name}{DEFAULT_FILE_EXTENSION}"
            bucket_obj = get_bucket(self.right_post.bucket_name)
            blob = bucket_obj.get_blob(blob_name)
            if not blob or not blob.exists():
                raise NotFound(f"Blob {blob_name} does not exist in bucket {bucket_obj.name} for delta {self.delta_id}")
            if blob.size > int(environ["MAXIMUM_WORKBOOK_FILE_SIZE_BYTES"]):
                raise PostFileTooLarge(
                    f"File size exceeds maximum allowed {environ['MAXIMUM_WORKBOOK_FILE_SIZE_BYTES']} in delta {self.delta_id}")

            blob.download_to_filename(local_file_path)
            yield local_file_path
            os.remove(local_file_path)

    # used only in dev, and an almost exact dupe of a similar method in Post.
    def fetch_report_file(self, tmpdirname):
        if environ["ENVIRONMENT"] == "production" or environ["ENVIRONMENT"] == "staging":
            raise Exception("Naughty cowboy!")
        human_filename = "change-report.xlsx"
        blob_name = f"{self.delta_id}_{ENGINE_VERSION}"
        bucket_obj = get_bucket(self.right_post.bucket_name)
        blob = bucket_obj.blob(blob_name)
        local_file_path = Path(tmpdirname) / human_filename
        blob.download_to_filename(local_file_path)
        return local_file_path

    def generate_signed_url(self):
        if self.status != DELTA_STATUS.COMPLETE.value:
            raise DeltaNotReadyException(f"Unable to create signed url for delta: {self.delta_id}")

        credentials, _ = auth.default(scopes=['https://www.googleapis.com/auth/cloud-platform'])
        r = Request()
        credentials.refresh(r)

        bucket = get_bucket(self.right_post.bucket_name)
        blob_name = self.change_report_blob_name()
        blob = bucket.blob(blob_name)
        if not blob or not blob.exists():
            raise NotFound(f"Blob {blob_name} does not exist in bucket {bucket.name}")
        service_account_email = environ["GCP_SERVICEACCOUNT"]
        if hasattr(credentials, "service_account_email"):
            service_account_email = credentials.service_account_email
        url = blob.generate_signed_url(
            version="v4",
            expiration=timedelta(minutes=15),
            method="GET",
            service_account_email=service_account_email,
            access_token=credentials.token)
        return url

    @classmethod
    def _store_changeset(cls, tx, delta_id, target, action, row_changes):
        result = tx.run(
            "MATCH (d:delta { delta_id: $delta_id }) \
            MERGE (c:changeset { target: $target, action: $action, delta_id: $delta_id, row_changes: $row_changes}) \
            MERGE (d)-[r:CONTAINS]->(c)",
            delta_id=delta_id,
            target=target,
            action=action,
            row_changes=row_changes
        )
        return [row for row in result]

    def save_changeset(self, changeset):
        if "row_changes" not in changeset:
            changeset["row_changes"] = {}

        self._session.execute_write(
            self._store_changeset,
            self.delta_id,
            changeset["target"],
            changeset["action"],
            json.dumps(changeset["row_changes"])
        )
        self._save_changeset_to_blob(copy.deepcopy(changeset))

    def _delete_changesets(self):

        # Context nodes have to be deleted first so things don't go boom boom
        self.__delete_context_nodes()

        if not self.changesets:
            print("No changesets to delete for delta", self.delta_id)
            return
        clear_summaries_query = "MATCH (d:delta { delta_id: $delta_id }) REMOVE d.summaries"
        del_changesets_and_delta = """MATCH (d:delta { delta_id: $delta_id })
                                    OPTIONAL MATCH (d)-[:CONTAINS]->(c:changeset)
                                    OPTIONAL MATCH (c)-[:CONTAINS]->(x:changes)
                                        DETACH DELETE x, c"""
        if os.environ["ENVIRONMENT"] not in ["development", "test"]:
            del_changesets_and_delta = """call apoc.periodic.iterate(
                                    'MATCH (d:delta { delta_id: $delta_id })
                                    OPTIONAL MATCH (d)-[:CONTAINS]->(c:changeset)
                                    OPTIONAL MATCH (c)-[:CONTAINS]->(x:changes)',
                                    ','DETACH DELETE x, c',
                                    {batches:1000})"""
        get_graph_client().query(self._session, del_changesets_and_delta, delta_id=self.delta_id)
        get_graph_client().query(self._session, clear_summaries_query, delta_id=self.delta_id)

    def __delete_context_nodes(self):
        if not self.changesets:
            print("No changesets, don't need to delete context nodes for delta", self.delta_id)
            return
        # context cells are all the unchanged cells in the whole wb. delete them in parts, independently. they're heavy!!
        del_context_query = "MATCH (d:delta { delta_id: $delta_id })-[:CONTAINS]->(c:changeset)-[r:CONTAINS]->(x:context) \
                        WITH x LIMIT 10000 DETACH DELETE x RETURN COUNT(x)"  # del 10k nodes per transaction
        context_remains = True
        while context_remains:
            results = get_graph_client().query(self._session, del_context_query, delta_id=self.delta_id)
            if results[0][0] == 0:
                context_remains = False

    def _prepare_for_recalculation(self):

        if self.status in [DELTA_STATUS.NEW.value, DELTA_STATUS.WAITING_FOR_POSTS.value]:
            print(
                f"Tried to prepare delta {self.delta_id} for recalculation, but it is {self.status}, aborting [_prepare_for_recalculation]")
            return

        if self.status == DELTA_STATUS.COMPLETE.value or self.is_stuck_processing():
            self._delete_changesets()
        else:
            print(f'Tried to recalculate delta {self.delta_id} but it is still being processed, aborting [_prepare_for_recalculation]')

    def purge_log(self):
        purge_log_query = "MATCH (d:delta { delta_id: $delta_id }) SET d.status_log = []"
        get_graph_client().query(self._session, purge_log_query, delta_id=self.delta_id)

    def delete(self):
        self._delete_changesets()
        del_delta_query = "MATCH (d:delta { delta_id: $delta_id }) DETACH DELETE d"
        get_graph_client().query(self._session, del_delta_query, delta_id=self.delta_id)

    def update_status(self, new_status: str, message: str = None, elapsed_time: List[float] = None):
        timestamp = utc_now()
        timestamp_str = utc_now_str()
        if elapsed_time:
            try:
                elapsed = ', '.join([f"{float(t):.2f}s" for t in elapsed_time])
                # trying the above, not sure why it's failing. if it keeps failing, fall back to string:
                # elapsed = ', '.join([f"{t:.2f}s" if isinstance(t, float) else t for t in elapsed_time])
                elapsed_time = f", took {elapsed}"
                message = f"{message}{elapsed_time}"
            except Exception as e:
                print(f"Error formatting elapsed time {elapsed_time}: {e}")
        else:
            elapsed_time = ""

        # hopefully temporary migration for old status log format
        if self.status_log:
            for i, entry in enumerate(self.status_log):
                if isinstance(entry, list) and isinstance(entry[0], str):
                    self.status_log[i] = AuditLogEntry(
                        attribute='status',
                        value=entry[0],
                        timestamp=entry[1],
                        message=entry[2]
                    )

        self.status_log.append(AuditLogEntry(
            attribute="status",
            value=new_status,
            message=message
        ))
        if self.status != new_status:
            self.date_modified = timestamp_str
            print(f"Delta {self.delta_id} status {self.status} => {new_status} - {message} [{short_datetime(timestamp)}]")
        else:
            print(f"Delta {self.delta_id} status called (no change) {self.status} - {message} [{short_datetime(timestamp)}]")
        self.status = new_status
        self.save()

    def calculate_or_queue(self, message=None):
        if environ.get("SKIP_CALCS", False):
            return
        # if you can't queue, then process, otherwise queue
        # QUEUES_AVAIALBLE is False on local dev to bypass and is not used on deployed environments
        if environ.get("QUEUES_AVAILABLE", "False") != "True":
            self.update_status(DELTA_STATUS.PROCESSING.value, message)
            return self.calculate()
        self.update_status(DELTA_STATUS.QUEUED.value, message)
        self.queue_task()

    def queue_task(self, task_type="delta-calc"):
        # TODO: can we check what's in queue, and manage queue state?
        task_name = f"{self.delta_id}-{ENGINE_VERSION}-{task_type}"
        process_path = f"/task/delta?delta_id={self.delta_id}"
        queue_name = GCP_DISPATCH_QUEUE_NAME
        print(f"Queueing {task_type} {self.delta_id} for processing")
        queue_google_task(task_name, process_path, queue_name)

    def maybe_attempt_computation(self):

        if self.status == DELTA_STATUS.TOO_BIG.value:
            print(f"Delta {self.delta_id} is too big, aborting [maybe_attempt_computation]")
            return

        if self.status in [DELTA_STATUS.WAITING_FOR_POSTS.value, DELTA_STATUS.NEW.value]:
            if self.posts_are_ready():
                return self.calculate_or_queue("Posts ready, calculating delta")
            else:
                return self.update_status(DELTA_STATUS.WAITING_FOR_POSTS.value, "Waiting for posts, not calculating delta")

        try:
            if self.is_actively_processing(quiet=False):
                return
        except DeltaStuckProcessingException:
            return self.calculate_or_queue("Previous calculation timed out, retrying")

        if self.is_obsolete():
            return self.calculate_or_queue(f"Delta is obsolete, recalculating (engine version {self.engine_version} => {ENGINE_VERSION})")

        elif self.status == DELTA_STATUS.COMPLETE.value:
            return

        print(f"Delta {self.delta_id} is in status {self.status}, decided not to recompute [maybe_attempt_computation]")

    def is_actively_processing(self, last_updated_date: Union[datetime, str] = None, quiet=True):

        if self.status == DELTA_STATUS.WAITING_FOR_POSTS.value:
            if not quiet:
                print(f"Delta {self.delta_id} is still {self.status}, started {self.date_modified} [is_actively_processing]")
            return False

        if self.status not in [DELTA_STATUS.QUEUED.value, DELTA_STATUS.PROCESSING.value]:
            return False

        if not last_updated_date and not self.date_modified:
            if self.status_log:
                if isinstance(self.status_log[-1], AuditLogEntry):
                    try:
                        last_updated_date = datetime.fromisoformat(self.status_log[-1].timestamp)
                    except Exception as e:
                        print(
                            f"Error checking processing timeout while trying to parse status_log as an AuditLogEntry: {e} [is_actively_processing]")
                elif isinstance(self.status_log[-1], list):
                    # Temporary while we migrate to AuditLogEntry because Brandon didn't want to write a migration
                    try:
                        last_updated_date = datetime.fromisoformat(self.status_log[-1][1])
                    except Exception as e:
                        print(f"Error checking processing timeout while trying to parse status_log as a list: {e} [is_actively_processing]")
            else:
                if not quiet:
                    print(f'No date modified for delta {self.delta_id}, assuming not actively processing [is_actively_processing]')
                return False

        # Correct the date because pydantic loves strings
        if isinstance(last_updated_date, str):
            last_updated_date = datetime.fromisoformat(last_updated_date)
        elif not last_updated_date and isinstance(self.date_modified, str):
            last_updated_date = datetime.fromisoformat(self.date_modified)
        elif isinstance(self.date_modified, datetime):
            last_updated_date = self.date_modified
        elif not last_updated_date:
            raise ValueError(f'Unexpected type for last_updated_date: {type(last_updated_date)} [is_actively_processing]')

        dt = short_datetime(last_updated_date)
        time_since_last_retry = utc_now() - last_updated_date

        if (time_since_last_retry < timedelta(seconds=DELTA_PROCESSING_TIMEOUT_SECONDS)):

            will_retry_in = DELTA_PROCESSING_TIMEOUT_SECONDS - time_since_last_retry.seconds

            if not quiet:
                print(
                    f"Delta {self.delta_id} is still {self.status} -",
                    f" nothing to do, will retry in {will_retry_in}s",
                    f" (started at {dt}) [is_actively_processing]")
            return True
        else:
            raise DeltaStuckProcessingException(f"Delta {self.delta_id} ({self.status}) timed out -",
                                                f"should recalculate, last updated {dt}")

    def is_stuck_processing(self):
        if self.status not in [DELTA_STATUS.QUEUED.value, DELTA_STATUS.PROCESSING.value, DELTA_STATUS.COMPLETE.value]:
            return False
        try:
            return not self.is_actively_processing()
        except DeltaStuckProcessingException as e:
            # self.update_status(self.status, "Previous calculation timed out")
            print(f"Delta {self.delta_id} is stuck processing, previous calculation timed out [is_stuck_processing]")
            print(e)
            return True

    def posts_are_ready(self):
        return self.left_post.sheets != [] and self.right_post.sheets != []

    def is_obsolete(self):
        if self.status in [DELTA_STATUS.NEW.value, DELTA_STATUS.WAITING_FOR_POSTS.value]:
            return False
        else:
            return self.engine_version > 0 and self.engine_version < ENGINE_VERSION

    def calculate(self):

        obs_log = f'Obsolete delta {self.engine_version} => {ENGINE_VERSION}, recalculated' if self.is_obsolete(
        ) else 'Delta + summaries finished processing'
        if self.is_obsolete() or self.is_stuck_processing():
            self._prepare_for_recalculation()

        if not self.posts_are_ready():
            self.update_status(
                DELTA_STATUS.WAITING_FOR_POSTS.value,
                f"Calculate delta called, but posts are not ready (left sheets: {len(self.left_post.sheets)}, \
                right sheets: {len(self.right_post.sheets)}) [calculate]")
            raise PostFileNotProcessedException("Calculate delta failed, left or right post")
        start = time.time()
        with self.left_post.fetch_workbook() as left_wb:
            with self.right_post.fetch_workbook() as right_wb:
                required_keys = detect_required_keys(left_wb, right_wb)
                if required_keys:
                    right_wb.add_required_keys(required_keys)
                    left_wb.add_required_keys(required_keys)
                self._changesets = left_wb.calculate_delta(right_wb)
        calc_elapsed = time.time() - start

        self.engine_version = ENGINE_VERSION
        self.summaries = self.calc_summaries()
        final_elapsed = time.time() - start - calc_elapsed
        print(f"Delta {self.delta_id} finished processing. Generating report.")
        self.update_status(DELTA_STATUS.COMPLETE.value, obs_log, [calc_elapsed, final_elapsed])
        self.generate_and_store_change_report()
        print(f"Delta {self.delta_id} report finished generating.")
        self.notify()

    def notify(self):
        """Send notifications of a newly complete delta to all folio members"""
        user = self.left_post.owner
        for folio in self.left_post.folios():
            recipients = [x.email for x in folio.get_collaborators(
                status=COLLABORATOR_STATUS.ACCEPTED)]
            recipients.append(folio.owner_rel.subject.email)
            print(f"Notifying {recipients} of delta completion for {self.delta_id}")
            send_new_version_email(
                user.username,
                folio.name,
                utc_now_str(),
                F"{environ['APP_BASE_URL']}{folio.url}",
                F"{environ['APP_BASE_URL']}/settings/profile",
                recipients)


def detect_required_keys(left_wb, right_wb):
    required_keys = {}
    # JMC: Match on sheet name and header row
    if "Demand Detail" in right_wb.wb.sheetnames and right_wb.wb["Demand Detail"]["A1"].value == "Due Date":
        required_keys["Demand Detail"] = [7, 16]  # [1, 2]
    for sheetname in right_wb.wb.sheetnames:
        for row in right_wb.wb[sheetname].iter_rows(min_row=1, max_row=1):
            for cell_idx, cell in enumerate(row, 1):
                if cell.value in ["id", "ID", "Id"] or isinstance(cell.value, str) and "delving_key" in cell.value:
                    if not required_keys.get(sheetname):
                        required_keys[sheetname] = []
                    required_keys[sheetname].append(cell_idx)
    return required_keys
