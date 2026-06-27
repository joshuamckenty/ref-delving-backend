import datetime
from os import environ
from pprint import pprint
from typing import List, Optional

from api.google import queue_google_task
from api.models.delta_record import DeltaRecord
from api.models.edges import CompletedInboundEdge, GeneratedEdge, LeftEdge, RightEdge
from api.models.base import GCP_DISPATCH_QUEUE_NAME, GraphModel
from pydantic import Field
from api.models import generate_id, get_graph_client
from mergedeep import merge
from api.models.folio import PROVENANCE_GENERATED, Folio

from api.models.post import POST_STATUS_ARCHIVED, Post

CHANGESET_KEY_DELVING_WB_LEVEL = "_delving_wb_level"
SHEET_LEVEL_ACTION_ADDED = "added"
SHEET_LEVEL_ACTION_DELETED = "deleted"
REVIEW_STATUS_UNREVIEWED = "UNREVIEWED"
REVIEW_STATUS_ACCEPTED = "ACCEPTED"
REVIEW_STATUS_REJECTED = "REJECTED"


class Review(GraphModel):
    __base_label__ = "review"
    __pk_field__ = "review_id"
    __included__ = ["left_delta_id", "right_delta_id", "left_delta", "right_delta", "author", "approver", "date_completed"]
    review_id: str = Field(default_factory=generate_id)
    left_delta_rel: Optional[LeftEdge] = Field(repr=False, exclude=True)
    right_delta_rel: Optional[RightEdge] = Field(repr=False, exclude=True)
    generated_post_rel: Optional[GeneratedEdge] = Field(default=None, repr=False, exclude=True)
    completed_review_rel: Optional[CompletedInboundEdge] = Field(exclude=True, repr=False)
    folio_id: str = Field()
    changesets: dict = Field({}, repr=False)
    status: str = Field(default="UNSTARTED")

    @property
    def left_delta_id(self):
        return self.left_delta_rel and self.left_delta_rel.object.delta_id or None

    @property
    def right_delta_id(self):
        return self.right_delta_rel and self.right_delta_rel.object.delta_id or None

    @property
    def left_delta(self) -> DeltaRecord:
        return self.left_delta_rel and self.left_delta_rel.object or None

    @property
    def right_delta(self) -> DeltaRecord:
        return self.right_delta_rel and self.right_delta_rel.object or None

    @property
    def author(self):
        return {"username": self.right_delta.right_post.username,
                "picture": self.right_delta.right_post.owner_picture}

    @property
    def approver(self):
        if self.completed_review_rel:
            return {"username":  self.completed_review_rel.subject.username,
                    "picture":  self.completed_review_rel.subject.picture}

    @property
    def date_completed(self):
        return self.completed_review_rel.date_completed if self.completed_review_rel else None

    def queue_calculation(self):
        task_name = f"review-prep-{self.review_id}"
        process_path = f"/task/prepare-review?review_id={self.review_id}"
        queue_name = GCP_DISPATCH_QUEUE_NAME
        queue_google_task(task_name, process_path, queue_name)

    def calculate(self):
        if self.left_delta.status in ["failed", "too_big"]:
            raise Exception("Could not compute parallel changes within the current workbook.")
        if self.right_delta.status in ["failed", "too_big"]:
            raise Exception("Could not compute contributed changes to the current workbook.")

        if self.left_delta.status != "complete" or self.right_delta.status != "complete":
            raise Exception("Deltas aren't ready yet...")
        self._calculate()
        self.save()

    def _calculate(self):
        merged_csets = {
            CHANGESET_KEY_DELVING_WB_LEVEL: {
                "changes": {},
            }
        }
        for changeset in self.left_delta.changesets:
            merged_csets[changeset["target"]] = {
                "target": changeset["target"],
                "action": changeset["action"],
                "changes": {},
                "context": changeset["context"],
            }
            for key, change in changeset["changes"].items():
                merged_csets[changeset["target"]]["changes"][key] = {
                    "left": change.copy(), "final": {}, "status": REVIEW_STATUS_UNREVIEWED, "sheet_name": changeset["target"]
                }
            self._apply_left_wb_changes(changeset, merged_csets)
        for changeset in self.right_delta.changesets:
            if changeset["target"] not in merged_csets:
                merged_csets[changeset["target"]] = {
                    "target": changeset["target"],
                    "action": changeset["action"],
                    "changes": {},
                    "context": {}
                }

            for key, change in changeset["changes"].items():
                if key not in merged_csets[changeset["target"]]["changes"]:
                    merged_csets[changeset["target"]]["changes"][key] = {
                        "status": REVIEW_STATUS_UNREVIEWED, "sheet_name": changeset["target"], "final": {}
                    }
                else:
                    merged_csets[changeset["target"]]["changes"][key].update({"is_conflict": True})
                merged_csets[changeset["target"]]["changes"][key].update({"right": change.copy()})

            self._apply_right_wb_changes(changeset, merged_csets)
            merged_csets[changeset["target"]]["context"].update(changeset["context"])
        self.changesets = merged_csets

    def _apply_left_wb_changes(self, changeset, merged_csets):
        if merged_csets[changeset["target"]]["action"] in ["added", "deleted"]:
            sheet_key = f'sheet://{changeset["target"]}'
            merged_csets[CHANGESET_KEY_DELVING_WB_LEVEL]["changes"][sheet_key] = {
                "left": {
                    "action": merged_csets[changeset["target"]]["action"],
                    "sheet_name": changeset["target"],
                    "target": sheet_key
                },
                "final": {},
                "status": REVIEW_STATUS_UNREVIEWED
            }

    def _apply_right_wb_changes(self, changeset, merged_csets):
        sheet_key = f'sheet://{changeset["target"]}'
        if any([changeset["action"] in ["added", "deleted"],
                sheet_key in merged_csets[CHANGESET_KEY_DELVING_WB_LEVEL]["changes"]]):

            right = {
                "action": changeset["action"],
                "sheet_name": changeset["target"],
                "target": sheet_key
            }
            if sheet_key in merged_csets[CHANGESET_KEY_DELVING_WB_LEVEL]["changes"]:
                # found a potential conflict
                if len(changeset["changes"]) > 0:
                    merged_csets[CHANGESET_KEY_DELVING_WB_LEVEL]["changes"][sheet_key]["is_conflict"] = True
                    right["action"] = changeset["action"]
                    right["child_changes"] = len(changeset["changes"])
                    merged_csets[changeset["target"]]["changes"] = {}
                elif len(merged_csets[changeset["target"]]["changes"]) > 0:
                    merged_csets[CHANGESET_KEY_DELVING_WB_LEVEL]["changes"][sheet_key]["is_conflict"] = True
                    right["action"] = changeset["action"]
                    right["child_changes"] = len(merged_csets[changeset["target"]]["changes"])
            else:
                # clear changes here so we don't have cell-level changes for the sheet conflict
                # where it appears in the review items list
                merged_csets[CHANGESET_KEY_DELVING_WB_LEVEL]["changes"][sheet_key] = {}

            merged_csets[CHANGESET_KEY_DELVING_WB_LEVEL]["changes"][sheet_key].update(
                {"right": right, "final": {}, "status": REVIEW_STATUS_UNREVIEWED}
            )

    def add_decision(self, decisions):
        self.changesets = merge(self.changesets, decisions)
        self.status = "STARTED"
        self.save()

    def complete_review(self, force=False):
        if force:
            raise Exception("Force apply isn't supported yet.")

        for target, changeset in self.changesets.items():
            for key, change in changeset["changes"].items():
                if "right" in change and change["status"] == REVIEW_STATUS_UNREVIEWED:
                    raise Exception("Can't apply an incomplete review without FORCING.")

        self.status = "COMPLETE"
        if environ.get("QUEUES_AVAILABLE", "False") == "True":
            self.queue_apply_review()
        else:
            self.apply_review()
        self.save()

    def queue_apply_review(self):
        task_name = f"review-processing-{self.review_id}"
        process_path = f"/task/process-review?review_id={self.review_id}"
        queue_name = GCP_DISPATCH_QUEUE_NAME
        queue_google_task(task_name, process_path, queue_name)

    def _delta_from_review(self):
        delta = []
        skip_sheets = []
        # loop through all changesets on the right and remove any that are status rejected
        for target, changeset in self.changesets.items():
            if target != CHANGESET_KEY_DELVING_WB_LEVEL:
                continue
            for key, change in changeset["changes"].items():
                if change["status"] == REVIEW_STATUS_REJECTED:
                    skip_sheets.append(key)
                elif change["status"] == REVIEW_STATUS_ACCEPTED:
                    sheet_name = change["final"]["sheet_name"]
                    # Get the right changeset's changes for this sheet and re-add them
                    # we don't have the changes in the review, so we have to get them
                    # from the changeset.
                    for delta_changeset in delta:
                        if delta_changeset["target"] == sheet_name:
                            delta_changeset["action"] = change["final"]["action"]
                            for right_change in self.right_delta.changesets:
                                if right_change["target"] == sheet_name:
                                    delta_changeset["changes"] = right_change["changes"]
                                    break
                            break

        for changeset in self.right_delta.changesets:
            if f'sheet://{changeset["target"]}' in skip_sheets:
                continue
            final_cset = {
                "target": changeset["target"],
                "action": changeset["action"],
                "changes": {},
            }
            if changeset["target"] in self.changesets:
                for key, change in self.changesets[changeset["target"]]["changes"].items():
                    if change["final"] != {}:
                        final_cset["changes"][key] = change["final"]
            delta.append(final_cset)

        return delta

    def apply_review(self):
        new_path = None
        merged_post = None
        target_post = self.left_delta.right_post
        source_post = self.right_delta.right_post
        delta = self._delta_from_review()
        with target_post.fetch_workbook() as target_wb:
            with source_post.fetch_workbook() as source_wb:
                final_wb = target_wb.copy()
                source_wb_writable = source_wb.copy()
                final_wb.apply_delta(delta, source_wb=source_wb_writable, force=True)
                filename = f"merged-{source_post.filename}"
                new_path = target_wb.sheet_path.with_name(filename)
                final_wb.save(new_path)
                with open(new_path, "rb") as file_object:
                    merged_post = Post.create_post_from_file(self._session, file_object, filename, self.left_delta.right_post.owner)
        folio: Folio = Folio.get_by(session=self._session, folio_id=self.folio_id)
        folio.claim_post(merged_post, provenance=PROVENANCE_GENERATED)

        self.generated_post_rel = GeneratedEdge(session=self._session, object=merged_post,
                                                date_generated=datetime.datetime.now().timestamp())
        self.save()

        folio.update_post_status(source_post, POST_STATUS_ARCHIVED)
        return merged_post

    @classmethod
    def get_by_proposed_post(cls, session,  post_id):
        query_str = "MATCH (p:post {post_id: $post_id})<-[a:RIGHT]-(d: delta)<-[b:RIGHT]-(x: review)"
        query_str += cls._build_query_edges()
        records = get_graph_client().query_ro(session, query_str, post_id=post_id)
        review = cls._instances_from_records(session, records)
        return review

    @classmethod
    def get_by_merged_post(cls, session,  post_id):
        query_str = "MATCH (p:post {post_id: $post_id})<-[a:GENERATED]-(x: review)"
        query_str += cls._build_query_edges()
        records = get_graph_client().query_ro(session, query_str, post_id=post_id)
        review = cls._instances_from_records(session, records)
        return review
