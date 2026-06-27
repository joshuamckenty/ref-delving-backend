import time
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from os import environ
from pprint import pprint
from urllib.parse import quote

import pytest

from api.controllers.delta import chunk_rows, task_calc_delta
from api.models import get_graph_client
from api.models.delta_record import (DELTA_NOT_FOUND_EXCEPTION_MESSAGE,
                                     DELTA_STATUS, DeltaRecord)
from api.models.folio import Folio
from api.models.post import POST_NOT_FOUND_EXCEPTION_MESSAGE, Post
from api.models.test.test_delta_model import prep_delta
from api.test.helpers import (create_post_from_delve_workbook,
                              ten_minutes_ago_str)
from engine.delvewb import ENGINE_VERSION


@pytest.fixture(scope="class")
def basic_delta(session, default_delving_user, merge_cell_a, merge_cell_a_b1):
    left_post = create_post_from_delve_workbook(session, merge_cell_a, default_delving_user)
    right_post = create_post_from_delve_workbook(session, merge_cell_a_b1, default_delving_user)
    delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, right_post.post_id)
    delta.calculate()
    return delta


class TestDeltaController:

    def test_delta_controller_returns_engine_info(self, session, unauthorized_user_client):
        result = unauthorized_user_client.get("/delta/engine/info")
        assert result.status_code == HTTPStatus.OK
        engine_info = result.json()
        assert engine_info["engine_version"] == ENGINE_VERSION

    def test_get_delta_from_id(self, session, default_user_session, basic_delta):
        delta_resp = default_user_session["client"].get(f"/delta/{basic_delta.delta_id}")
        assert delta_resp.status_code == HTTPStatus.OK
        fetched_delta = delta_resp.json()
        assert fetched_delta["delta_id"] == basic_delta.delta_id
        assert "summaries" in fetched_delta
        assert len(fetched_delta["summaries"]) > 0

    def test_get_delta_summary_from_public_folio(self, unauthorized_user_client, basic_folio, default_delving_user, default_user_session):
        old_skip = environ.get("SKIP_CALCS", False)
        del environ["SKIP_CALCS"]
        basic_folio.public = True
        basic_folio.save()
        left_post, right_post = basic_folio.post_objs[0:2]
        url = f"/{default_delving_user.username}/{basic_folio.slug}/delta/{left_post.post_id}/{right_post.post_id}"
        result = unauthorized_user_client.get(url)
        assert result.status_code == HTTPStatus.CREATED

        basic_folio.public = False
        basic_folio.save()

        result = unauthorized_user_client.get(url)
        assert result.status_code == HTTPStatus.NOT_FOUND

        result = default_user_session["client"].get(url)
        assert result.status_code == HTTPStatus.OK
        if old_skip:
            environ["SKIP_CALCS"] = old_skip

    # PRAGMA: Removing this soon, looks like a dupe test and we're calling the graph. Should just use the get_engine_version.
    # def test_deltas_from_old_engine_versions_are_recomputed(
    #         self, session, default_user_session, basic_delta: DeltaRecord):

    #     old_skip = environ.get("SKIP_CALCS", False)
    #     del environ["SKIP_CALCS"]

    #     delta_resp = default_user_session["client"].get(
    #         f"/delta?delta_id={basic_delta.delta_id}"
    #     )

    #     assert delta_resp.status_code == HTTPStatus.OK
    #     fetched_delta = delta_resp.json()
    #     assert fetched_delta["engine_version"] == ENGINE_VERSION

    #     basic_delta.engine_version = 0
    #     basic_delta.save()

    #     delta_resp = default_user_session["client"].get(
    #         f"/delta?delta_id={basic_delta.delta_id}"
    #     )
    #     assert delta_resp.status_code == HTTPStatus.OK
    #     resp_json = delta_resp.json()
    #     assert resp_json["status"] == "complete"
    #     fetched_delta = delta_resp.json()
    #     assert fetched_delta["engine_version"] == ENGINE_VERSION

    #     engine_version_query = "MATCH (d:delta {delta_id:$delta_id}) return d.engine_version"
    #     results = get_graph_client().query(session, engine_version_query, delta_id=basic_delta.delta_id)
    #     assert results[0][0] == ENGINE_VERSION

    #     # Set engine version to null
    #     null_engine_version_query = "MATCH (d:delta {delta_id:$delta_id}) set d.engine_version = null"
    #     get_graph_client().query(session, null_engine_version_query, delta_id=basic_delta.delta_id)

    #     delta_resp = default_user_session["client"].get(
    #         f"/delta?delta_id={basic_delta.delta_id}"
    #     )
    #     assert delta_resp.status_code == HTTPStatus.OK
    #     resp_json = delta_resp.json()
    #     assert resp_json["status"] == "complete"

    #     engine_version_query = "MATCH (d:delta {delta_id:$delta_id}) return d.engine_version"
    #     results = get_graph_client().query(session, engine_version_query, delta_id=basic_delta.delta_id)
    #     assert results[0][0] == ENGINE_VERSION

    #     if old_skip:
    #         environ["SKIP_CALCS"] = old_skip

    def test_delta_summary_contains_counts_and_not_changesets(
            self, session, default_user_session, basic_delta):

        delta_resp = default_user_session["client"].get(f"/delta?delta_id={basic_delta.delta_id}")

        old_skip = environ.get("SKIP_CALCS", False)
        del environ["SKIP_CALCS"]

        assert delta_resp.status_code == HTTPStatus.OK
        fetched_delta = delta_resp.json()
        summary = fetched_delta["summaries"][0]
        for key in ["changes", "context"]:
            assert key not in summary

        assert "action" in summary
        assert "summary" in summary
        assert summary["rows"] == [1, 2]
        assert summary["cols"] == ["B", "C", "D"]
        assert summary["summary"]["added"]["cell"]["data"] == 1
        assert summary["summary"]["deleted"]["cell"]["data"] == 1
        assert summary["summary"]["inserted"]["rows"] == 1

        if old_skip:
            environ["SKIP_CALCS"] = old_skip

    def test_delta_summary_contains_added_sheet(
        self, session,
        default_user_session,
        default_delving_user,
        two_sheets_single_cell_a,
        two_sheets_single_cell_b
    ):
        left_post = create_post_from_delve_workbook(session,
                                                    two_sheets_single_cell_a, default_delving_user
                                                    )
        right_post = create_post_from_delve_workbook(session, two_sheets_single_cell_b, default_delving_user)

        delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, right_post.post_id)
        delta.calculate()
        delta_resp = default_user_session["client"].get(
            f"/delta?delta_id={delta.delta_id}"
        )
        fetched_delta = delta_resp.json()
        assert fetched_delta["summaries"][0]["target"] == "Sheet1"
        assert fetched_delta["summaries"][0]["action"] == "unchanged"
        assert fetched_delta["summaries"][1]["target"] == "Sheet a"
        assert fetched_delta["summaries"][1]["action"] == "deleted"
        assert fetched_delta["summaries"][2]["target"] == "Sheet b"
        assert fetched_delta["summaries"][2]["action"] == "added"

    def test_delta_controller_returns_posts_with_column_width_properties(
            self, session, default_user_session, default_delving_user, single_cell_a, single_cell_b1):
        left_post = create_post_from_delve_workbook(session, single_cell_a, default_delving_user)
        right_post = create_post_from_delve_workbook(session, single_cell_b1, default_delving_user)

        delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, right_post.post_id)
        # Calculation happens background queued in prod. Pragma: underlying API too hard to test.
        delta.calculate()

        delta_resp = default_user_session["client"].get(f"/delta/{delta.delta_id}")
        assert delta_resp.status_code == HTTPStatus.OK

        right_post = delta_resp.json()["right_post"]
        assert "sheets" in right_post
        sheets = right_post["sheets"]
        width = sheets[0]["columns"]["A"]["width"]
        assert width == 13

    def test_delta_controller_does_not_return_changesets(self, session, default_user_session, basic_folio):
        delta = DeltaRecord.get_or_create_by_post_ids(session, basic_folio.post_objs[0].post_id, basic_folio.post_objs[1].post_id)
        delta.calculate()
        delta_resp = default_user_session["client"].get(f"/delta/{delta.delta_id}")
        assert 'changesets' not in delta_resp.json()

    def test_delta_controller_returns_changeset_for_sheet_name(
        self, session,
        default_user_session,
        default_delving_user,
        multi_sheet_changes_a,
        multi_sheet_changes_a_b1,
    ):
        left_post = create_post_from_delve_workbook(session,
                                                    multi_sheet_changes_a, default_delving_user
                                                    )
        right_post = create_post_from_delve_workbook(session,
                                                     multi_sheet_changes_a_b1, default_delving_user
                                                     )

        delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, right_post.post_id)
        # Calculation happens background queued in prod. Pragma: underlying API too hard to test.
        delta.calculate()

        not_found = default_user_session["client"].get(
            f"/delta/{delta.delta_id}/changeset/ThisSheetDoesNotExist"
        )
        assert not_found.status_code == HTTPStatus.NOT_FOUND

        sheet_name = quote("Sheet1")
        changeset = default_user_session["client"].get(
            f"/delta/{delta.delta_id}/changeset/{sheet_name}"
        )
        assert changeset.status_code == HTTPStatus.OK
        changeset = changeset.json()
        assert changeset['sheet_name'] == sheet_name
        assert "cell://B2" in changeset["changes"]
        assert "cell://C2" not in changeset["changes"]

    def test_delta_controller_returns_changeset_for_unchanged_sheets(
        self, session,
        default_user_session,
        default_delving_user,
        two_sheets_single_cell_a, two_sheets_single_cell_b
    ):
        left_post = create_post_from_delve_workbook(session, two_sheets_single_cell_a, default_delving_user)
        right_post = create_post_from_delve_workbook(session, two_sheets_single_cell_b, default_delving_user)
        folio = Folio.create_folio(session, default_delving_user, "Test Folio")
        folio.claim_post(left_post)
        folio.claim_post(right_post)

        delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, right_post.post_id)
        delta.calculate()

        unchanged_sheet = "Sheet1"
        deleted_sheet = "Sheet a"
        added_sheet = "Sheet b"

        changeset_url = f"{default_delving_user.username}/{folio.slug}/delta/{delta.delta_id}/changeset/"

        deleted_result = default_user_session["client"].get(f"{changeset_url}{deleted_sheet}")
        assert deleted_result.status_code == HTTPStatus.OK

        added_result = default_user_session["client"].get(f"{changeset_url}{added_sheet}")
        assert added_result.status_code == HTTPStatus.OK

        unchanged_result = default_user_session["client"].get(f"{changeset_url}{unchanged_sheet}")
        assert unchanged_result.status_code == HTTPStatus.OK

    def test_delta_controller_returns_row_changes(self, session, default_user_session, default_delving_user, add_row_a, add_row_a_b1):
        left_post = create_post_from_delve_workbook(session, add_row_a, default_delving_user)
        right_post = create_post_from_delve_workbook(session, add_row_a_b1, default_delving_user)

        delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, right_post.post_id)
        delta.calculate()
        sheet_name = quote("Sheet1")
        changeset = default_user_session["client"].get(
            f"/delta/{delta.delta_id}/changeset/{sheet_name}"
        )
        assert changeset.status_code == HTTPStatus.OK
        changeset = changeset.json()
        assert changeset['sheet_name'] == sheet_name
        assert len(changeset["changes"]) == 4
        assert "cell://A3" in changeset["changes"]
        assert len(changeset["row_changes"]) == 1
        assert "row://3" in changeset["row_changes"]["inserted"]

    def test_delta_controller_raises_error_when_invalid_post_ids(self, default_user_session):
        default_user_session["client"].raise_server_exceptions = False
        delta_resp = default_user_session["client"].get(
            "/delta", params={"left_post_id": "invalid", "right_post_id": "invalid"}
        )

        assert delta_resp.status_code == HTTPStatus.NOT_FOUND
        assert delta_resp.json()["detail"] == DELTA_NOT_FOUND_EXCEPTION_MESSAGE

    def test_delta_controller_raises_error_when_invalid_right_post_id(self, basic_folio, default_delving_user, default_user_session):
        # default_user_session["client"].raise_server_exceptions = False
        left_post, right_post = basic_folio.post_objs[0:2]
        url = f"/{default_delving_user.username}/{basic_folio.slug}/delta/{left_post.post_id}/null?summary=true"
        result = default_user_session["client"].get(url)

        assert result.status_code == HTTPStatus.NOT_FOUND
        assert result.json()["detail"] == DELTA_NOT_FOUND_EXCEPTION_MESSAGE

    def test_delta_controller_raises_error_when_invalid_delta_id(self, default_user_session):
        default_user_session["client"].raise_server_exceptions = False
        delta_resp = default_user_session["client"].get(
            "/delta", params={"delta_id": "invalid"}
        )

        assert delta_resp.status_code == HTTPStatus.NOT_FOUND
        assert delta_resp.json()["detail"] == DELTA_NOT_FOUND_EXCEPTION_MESSAGE

    # FIXME: Delta allowed_delta does not return 400 right now because it breaks comments. Fix this and it.
    # def test_delta_controller_raises_400_when_no_params(self, default_user_session):
    #     default_user_session["client"].raise_server_exceptions = False
    #     delta_resp = default_user_session["client"].get("/delta")
    #     assert delta_resp.status_code == HTTPStatus.BAD_REQUEST

##############################

    # def test_delta_controller_works_when_posts_are_unprocessed(
    #         self, session, default_user_session, default_delving_user, basic_folio):

    #     old_skip = environ.get("SKIP_CALCS", False)
    #     del environ["SKIP_CALCS"]

    #     left_post, right_post = basic_folio.post_objs[0:2]
    #     left_post.sheets = []
    #     right_post.sheets = []
    #     left_post.save()
    #     right_post.save()

    #     assert left_post.sheets == []
    #     assert right_post.sheets == []

    #     url = f"/{default_delving_user.username}/{basic_folio.slug}/delta/{left_post.post_id}/{right_post.post_id}"
    #     delta_resp = default_user_session["client"].get(url)
    #     assert delta_resp.status_code == HTTPStatus.CREATED

    #     if old_skip:
    #         environ["SKIP_CALCS"] = old_skip

    def test_task_endpoint_performs_calculation(
        self, session, default_user_session, default_delving_user, single_cell_a, single_cell_b1
    ):
        left_post = create_post_from_delve_workbook(session, single_cell_a, default_delving_user)
        right_post = create_post_from_delve_workbook(session, single_cell_b1, default_delving_user)

        delta_resp = default_user_session["client"].get(
            "/delta",
            params={"left_post_id": left_post.post_id, "right_post_id": right_post.post_id},
        )

        delta_obj = delta_resp.json()
        assert "delta_id" in delta_obj
        assert delta_obj["status"] == DELTA_STATUS.NEW.value
        assert delta_resp.status_code == HTTPStatus.CREATED

        task_resp = default_user_session["client"].get(
            "/task/delta", params={"delta_id": delta_obj["delta_id"]}
        )

        assert task_resp.status_code == HTTPStatus.OK
        assert "delta_id" in task_resp.json()

        # assert that the delta in the DB is now finished.
        delta = DeltaRecord.get_by(session, delta_id=task_resp.json()["delta_id"])
        assert delta.status == "complete"
        assert len(left_post.sheets) > 0
        assert len(right_post.sheets) > 0

    def test_recalculcation_on_queued_and_obsolete(
        self, session, default_user_session, default_delving_user, single_cell_a, single_cell_b1
    ):
        # Removing SKIP_CALCS but this is somewhat dangerous because we don't know what this env setting is actually doing.
        old_skip = environ.get("SKIP_CALCS", False)
        del environ["SKIP_CALCS"]

        delta = prep_delta(session, default_delving_user, single_cell_a, single_cell_b1)

        delta_resp = default_user_session["client"].get(f"/delta/{delta.delta_id}")
        delta_resp = delta_resp.json()

        assert delta_resp["status"] == DELTA_STATUS.COMPLETE.value
        assert delta_resp["engine_version"] == max(ENGINE_VERSION, 23)

        delta.engine_version = 22
        delta.status = DELTA_STATUS.QUEUED.value
        delta.date_modified = ten_minutes_ago_str()
        delta.save()

        delta_resp = default_user_session["client"].get(f"/delta/{delta.delta_id}")
        delta_resp = delta_resp.json()

        assert delta_resp["status"] == DELTA_STATUS.COMPLETE.value
        assert delta_resp["engine_version"] == max(ENGINE_VERSION, 23)

        if old_skip:
            environ["SKIP_CALCS"] = old_skip
