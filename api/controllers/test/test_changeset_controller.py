from http import HTTPStatus
from os import environ
from test.test_helper_utils import has_only_rows, max_row_in_set

import pytest
from fastapi import HTTPException

from api.controllers.delta import CHANGESET_FILTERS, chunk_rows, parse_filters
from api.models.delta_record import DeltaRecord
from api.test.helpers import create_post_from_delve_workbook
from engine.delvewb import ENGINE_VERSION


class TestChangesetControllerUnitTests():

    def test_parse_filters(self):
        assert parse_filters(None) == {}
        assert parse_filters("") == {}
        with pytest.raises(HTTPException):
            parse_filters("foo")

        assert parse_filters("lod:context") == {"lod": CHANGESET_FILTERS['lod'].CONTEXT}
        assert parse_filters("lod:only_changes") == {"lod": CHANGESET_FILTERS['lod'].ONLY_CHANGES}
        assert parse_filters("lod:rows_with_changes") == {"lod": CHANGESET_FILTERS['lod'].FULL_SHEET}
        assert parse_filters("lod:full_sheet") == {"lod": CHANGESET_FILTERS['lod'].FULL_SHEET}

        # Rows with changes reverts to full sheet for now.
        # not supported yet, but additional filters would be:
        # lod:context,rows_with_changes;dataTypes:formula,string,date


class TestChangesetController():

    def test_changeset_returns_no_changes_or_context_with_summary(self, session, default_delving_user, default_user_session, change_types_a, change_types_b1):
        left_post = create_post_from_delve_workbook(session, change_types_a, default_delving_user)
        right_post = create_post_from_delve_workbook(session, change_types_b1, default_delving_user)
        delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, right_post.post_id)
        delta.calculate()
        sheet_name = "Sheet1"
        changeset = default_user_session["client"].get(f"/delta/{delta.delta_id}/changeset/{sheet_name}?summary=true").json()

        assert sorted([
            'action',
            'target',
            'delta_id',
            'engine_version',
            'status',
            'sheet_name',
            'rows',
            'cols',
            'max_rows',
            'post_metadata',
            'summary']) == sorted(changeset.keys())
        assert "changes" not in changeset
        assert "context" not in changeset

    def test_changeset_supports_pagination(
        self, session, default_user_session, default_delving_user, pagination_v1, pagination_v2
    ):
        # PRAGMA: This is a slow test, but a very important one, so let's try and not add @pytest.mark.slow
        # unless we have to. -BRS/SM

        left_post = create_post_from_delve_workbook(session, pagination_v1, default_delving_user)
        right_post = create_post_from_delve_workbook(session, pagination_v2, default_delving_user)
        delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, right_post.post_id)
        delta.calculate()
        sheet_name = "Sheet1"

        def get(query_string, status=HTTPStatus.OK):
            resp = default_user_session["client"].get(
                f"/delta/{delta.delta_id}/changeset/{sheet_name}?filters=lod:context&{query_string}"
            )
            assert resp.status_code == status
            json = resp.json()
            assert len(json) > 0
            return json

        # page
        p = 1  # p is a 1-based index
        changeset = get(f"page=1&rows_per_page=40")

        chunked_rows = chunk_rows(changeset['rows']['known'], 40)

        assert changeset['page']['next_row'] is not None
        while changeset['page']['next'] is not None:
            assert changeset['page']['curr'] == p
            assert changeset['page']['next'] == p + 1
            assert changeset['page']['next_row'] == chunked_rows[p][0]  # chunked_rows is a 0-based index :@
            assert has_only_rows(changeset['changes'], chunked_rows[p - 1])
            changeset = get(f"page={changeset['page']['next']}&rows_per_page=40")
            p += 1

        assert changeset['page']['curr'] == changeset['page']['last']

        # out of range page
        changeset = get("page=400", status=HTTPStatus.BAD_REQUEST)

        # all
        changeset = get("rows=all")
        assert len(changeset["rows"]["known"]) == 129
        assert changeset["rows"]["known"][-1] == 163
        assert changeset["rows"]["changes"][-1] == 163
        assert len(changeset['changes']) == 117
        assert has_only_rows(changeset['changes'], changeset["rows"]["changes"])
        assert has_only_rows(changeset['context'], changeset["rows"]["context"])

        # only context row
        changeset = get("rows=5")
        assert has_only_rows(changeset['changes'], [5])
        assert has_only_rows(changeset['context'], [5])

        # only changed row
        changeset = get("rows=6")
        assert has_only_rows(changeset['changes'], [6])
        assert has_only_rows(changeset['context'], [6])

        # get a bunch of rows
        changeset = get("rows=1,2,5,8,83")
        assert has_only_rows(changeset['changes'], [1, 2, 5, 8, 83])
        assert has_only_rows(changeset['context'], [1, 2, 5, 8, 83])

        changeset = get("rows=1-10,21-30")
        expected_range = list(range(1, 11)) + list(range(21, 31))
        assert has_only_rows(changeset['changes'], expected_range)
        assert has_only_rows(changeset['context'], expected_range)

        # start_row
        changeset = get("start_row=1&rows_per_page=10")
        assert has_only_rows(changeset['changes'], list(range(1, 13)))
        assert has_only_rows(changeset['context'], list(range(1, 14)))
        next_row = changeset['page']['next_row']

        changeset = get(f"start_row={next_row}&rows_per_page=10")
        assert not max_row_in_set(changeset['changes']) >= changeset['page']['next_row']

        changeset = get("start_row=400&rows_per_page=100", status=HTTPStatus.BAD_REQUEST)

        # rows_per_page without a page
        changeset = get("rows_per_page=42")
        assert has_only_rows(changeset['changes'], list(range(1, 50)))

    def test_changeset_supports_filtering(self, session, default_user_session, default_delving_user, context_a, context_a_b1):
        left_post = create_post_from_delve_workbook(session, context_a, default_delving_user)
        right_post = create_post_from_delve_workbook(session, context_a_b1, default_delving_user)
        delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, right_post.post_id)
        delta.calculate()

        sheet_name = "Sheet1"
        changeset = default_user_session["client"].get(f"/delta/{delta.delta_id}/changeset/{sheet_name}?filters=lod:full_sheet").json()

        assert len(changeset['changes']) == 1
        assert len(changeset['context']) == 90  # 15 (row_count) * 6 (col_count)

        changeset = default_user_session["client"].get(f"/delta/{delta.delta_id}/changeset/{sheet_name}?filters=lod:context").json()
        changeset_no_filters = default_user_session["client"].get(
            f"/delta/{delta.delta_id}/changeset/{sheet_name}?filters=lod:context").json()
        assert len(changeset['changes']) == 1
        assert len(changeset_no_filters['changes']) == 1
        assert len(changeset['context']) == 18
        assert len(changeset_no_filters['context']) == 18

        changeset = default_user_session["client"].get(f"/delta/{delta.delta_id}/changeset/{sheet_name}?filters=lod:only_changes").json()
        assert len(changeset['changes']) == 1
        assert len(changeset['context']) == 0

    def test_changeset_full_sheet_excludes_trailing_empty_rows(self, session, default_user_session, default_delving_user, sales_forecasting_for_row_ops_v2_small, sales_forecasting_for_row_ops_v3_small):
        left_post = create_post_from_delve_workbook(session, sales_forecasting_for_row_ops_v2_small, default_delving_user)
        right_post = create_post_from_delve_workbook(session, sales_forecasting_for_row_ops_v3_small, default_delving_user)
        delta = DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, right_post.post_id)
        delta.calculate()

        sheet_name = "Forecasting Input Model"
        changeset = default_user_session["client"].get(f"/delta/{delta.delta_id}/changeset/{sheet_name}?filters=lod:full_sheet").json()

        assert len(changeset['rows']['known']) == 42
        assert len(changeset['cols']['known']) == 3
