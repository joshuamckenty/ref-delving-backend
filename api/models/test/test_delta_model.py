import json
from datetime import datetime, timedelta, timezone
from os import environ

import pytest
from api.models.audit import AuditLogEntry
from api.models.delta_record import (DELTA_NOT_COMPUTED, DELTA_STATUS,
                                     MAX_CHANGESET_SIZE, DeltaRecord,
                                     collate_sheets)
from api.models.post import Post
from api.test.helpers import (create_post_from_delve_workbook,
                              ten_minutes_ago_str)
from engine.delvewb import ENGINE_VERSION, DelveWorkbook


def prep_delta(session, user, left_doc, right_doc):
    left_post = create_post_from_delve_workbook(session, left_doc, user)
    right_post = create_post_from_delve_workbook(session, right_doc, user)
    return DeltaRecord.get_or_create_by_post_ids(session, left_post.post_id, right_post.post_id)


def test_collate_sheet_lists(basic_folio):
    left_sheet_list = ['TOC', 'Summary', 'Left-Only', 'Last Sheet']
    right_sheet_list = ['Summary', 'Right-Only', 'Last Sheet']
    sheet_list = collate_sheets(left_sheet_list, right_sheet_list)
    assert sheet_list == ['TOC', 'Summary', 'Left-Only', 'Right-Only', 'Last Sheet']


def test_delta_can_be_deleted(session, fake_delving_user, single_cell_a, single_cell_b1):
    delta = prep_delta(session, fake_delving_user, single_cell_a, single_cell_b1)
    delta.calculate()
    delta_id = delta.delta_id
    assert delta_id is not None

    fresh_delta = DeltaRecord.get_by(session, delta_id=delta_id)
    assert fresh_delta is not None

    delta.delete()

    fresher_delta = DeltaRecord.get_by(session, delta_id=delta_id)
    assert fresher_delta is None


def test_deleting_large_delta_doesnt_break_memory(session, fake_delving_user, sample_sales_forecasting_a, sample_sales_forecasting_b):
    delta = prep_delta(session, fake_delving_user, sample_sales_forecasting_a, sample_sales_forecasting_b)
    delta.calculate()
    assert delta.delta_id is not None

    delta.delete()
    fetched_delta = DeltaRecord.get_by(session, delta_id=delta.delta_id)
    assert fetched_delta is None


def test_delta_string_representation_has_delta_id_and_changes(session, fake_delving_user, single_cell_b1, single_cell_a):
    delta = prep_delta(session, fake_delving_user, single_cell_a, single_cell_b1)

    assert delta.delta_id is not None
    delta.calculate()
    delta.changesets
    for changeset in delta._changesets:
        assert "changes" in changeset
    rehydrated_delta = json.loads(str(delta.json()))
    assert "delta_id" in rehydrated_delta
    assert "changesets" in rehydrated_delta
    assert json.loads(delta.json())["delta_id"] == delta.delta_id


def test_delta_has_status_attribute(session, fake_delving_user, single_cell_a, single_cell_b1):
    delta = prep_delta(session, fake_delving_user, single_cell_a, single_cell_b1)

    assert "status" in delta.dict()
    assert delta.dict()["status"] == "new"


def test_delta_has_engine_version(session, fake_delving_user, single_cell_a, single_cell_b1):
    delta = prep_delta(session, fake_delving_user, single_cell_a, single_cell_b1)
    assert "engine_version" in delta.dict()
    assert delta.engine_version == DELTA_NOT_COMPUTED


def test_delta_has_change_types(session, fake_delving_user, single_cell_b1, single_cell_a):
    delta = prep_delta(session, fake_delving_user, single_cell_a, single_cell_b1)
    delta.calculate()
    changeset = delta.dict()["changesets"][0]
    for change in changeset["changes"]:
        assert "action" in changeset["changes"][change]
        assert "cell_type" in changeset["changes"][change]
        assert "old_cell_type" in changeset["changes"][change]


def test_delta_summary_has_count_by_change_type(session, fake_delving_user, change_types_a, change_types_b1):
    delta = prep_delta(session, fake_delving_user, change_types_a, change_types_b1)
    delta.calculate()
    summary = delta.summary["summaries"][0]
    data_counts = [('changed', 1), ('added', 1), ('deleted', 1), ('mutated', 1)]
    formula_counts = [('changed', 1), ('added', 1), ('deleted', 1), ('mutated', 1)]
    for key, count in data_counts:
        assert summary['summary'][key]["cell"]["data"] == count
    for key, count in formula_counts:
        assert summary['summary'][key]["cell"]["formula"] == count


def test_row_insertion(session, fake_delving_user, add_row_a, add_row_a_b1):
    delta = prep_delta(session, fake_delving_user, add_row_a, add_row_a_b1)
    delta.calculate()

    fresh_delta = DeltaRecord.get_by(session, delta_id=delta.delta_id)
    fresh_delta.load_changesets()

    sheet1_changeset = fresh_delta.changesets[0]
    assert sheet1_changeset["row_changes"] is not None
    assert "row://3" in sheet1_changeset["row_changes"]["inserted"]
    assert 'row_changes/inserted/3' == sheet1_changeset["changes"]["cell://A3"]['impacted_by'][0]


def test_delta_summary_includes_row_inserts(session, fake_delving_user, add_row_a, add_row_a_b1):
    delta = prep_delta(session, fake_delving_user, add_row_a, add_row_a_b1)
    delta.calculate()

    fresh_delta = DeltaRecord.get_by(session, delta_id=delta.delta_id)

    summary = fresh_delta.summary["summaries"][0]
    assert summary["rows"] == [3]
    assert summary["cols"] == ['A', 'B', 'C', 'J']
    assert summary["context_rows"] == [2, 3, 4]
    assert "inserted" in summary["summary"]
    assert "added" not in summary["summary"]
    assert "deleted" not in summary["summary"]

    assert summary["summary"]["inserted"]["rows"] == 1


def test_delta_summary_includes_row_deletes(session, fake_delving_user, add_row_a, add_row_a_b1):
    delta = prep_delta(session, fake_delving_user, add_row_a_b1, add_row_a)
    delta.calculate()
    summary = delta.summary["summaries"][0]

    assert summary["target"] == "Sheet1"
    assert summary["action"] == "changed"
    assert summary["rows"] == [2]  # deleted rows show up at index of row above where to show them.
    assert summary["cols"] == ["A", "B", "C", "J"]
    assert summary['context_rows'] == [2, 3]
    assert summary['context_cols'] == ['A', 'B', 'C', 'J']
    assert "cells" not in summary["summary"]["deleted"]
    assert summary["summary"]["deleted"]["rows"] == 1


@pytest.mark.skip("Memory exhaustion until label and key storage is optimized")
def test_delta_status_set_to_too_big(session, fake_delving_user, single_cell_a, labelled_a):
    delta = prep_delta(session, fake_delving_user, single_cell_a, labelled_a)

    engine_delta = single_cell_a.calculate_delta(labelled_a)
    for changeset in engine_delta:
        if changeset["target"] == "Sheet1":
            assert len(changeset["changes"]) > MAX_CHANGESET_SIZE

    assert delta.dict()["changesets"] == []
    assert delta.dict()["status"] == "too_big"


def test_delta_model_contains_left_and_right_posts(session, fake_delving_user, single_cell_a, single_cell_b1):
    delta = prep_delta(session, fake_delving_user, single_cell_a, single_cell_b1)
    assert isinstance(delta.left_post, Post)
    assert isinstance(delta.right_post, Post)
    assert delta.left_post.filename == single_cell_a.filename
    assert delta.right_post.filename == single_cell_b1.filename
    assert "left_post" in delta.dict()
    assert "right_post" in delta.dict()
    assert delta.dict()["left_post"]["filename"] == single_cell_a.filename
    assert delta.dict()["right_post"]["filename"] == single_cell_b1.filename


def test_delta_summary_summaries_has_correct_row_col_count(session, default_delving_user, add_row_a_b4, add_row_a_b5):
    # This test will break when we remove inserts of blank lines
    delta = prep_delta(session, default_delving_user, add_row_a_b4, add_row_a_b5)
    delta.calculate()
    summary = delta.summaries[0]
    assert len(summary["rows"]) == 21
    assert len(summary["cols"]) == 2
    assert len(summary["context_rows"]) == 22
    assert len(summary["context_cols"]) == 5


def test_delta_get_by_does_not_get_all_the_things(session, default_delving_user, add_row_a_b4, add_row_a_b5):
    delta = prep_delta(session, default_delving_user, add_row_a_b4, add_row_a_b5)
    delta.calculate()

    new_delta = DeltaRecord.get_by(session, delta_id=delta.delta_id, shallow=True)
    assert new_delta._changesets == []


def test_delta_has_status_log(session, default_delving_user, add_row_a_b4, add_row_a_b5):
    delta = prep_delta(session, default_delving_user, add_row_a_b4, add_row_a_b5)
    delta.calculate()
    assert delta.status_log and isinstance(delta.status_log[-1], AuditLogEntry)
    assert delta.date_created is not None
    assert delta.date_modified is not None


def test_delta_status_log_is_updated(session, default_delving_user, add_row_a_b4, add_row_a_b5):
    delta = prep_delta(session, default_delving_user, add_row_a_b4, add_row_a_b5)
    assert delta.status == DELTA_STATUS.NEW.value
    delta.calculate()
    assert delta.status == DELTA_STATUS.COMPLETE.value

    assert len(delta.status_log) == 1
    assert delta.status_log[0].value == DELTA_STATUS.COMPLETE.value


def test_obsolete_delta_is_recalculated_and_logged(session, default_delving_user, add_row_a_b4, add_row_a_b5):
    delta: DeltaRecord = prep_delta(session, default_delving_user, add_row_a_b4, add_row_a_b5)
    delta.calculate()
    assert delta.status == DELTA_STATUS.COMPLETE.value
    delta.engine_version = ENGINE_VERSION - 1
    assert len(delta.status_log) == 1

    delta.calculate()  # Should never directly call calculate, but this is a test
    assert delta.status == DELTA_STATUS.COMPLETE.value
    assert len(delta.status_log) == 2
    assert delta.status_log[1].value == DELTA_STATUS.COMPLETE.value


def test_delta_status_log_handles_old_list_style_gracefully(session, default_delving_user, add_row_a_b4, add_row_a_b5):
    delta: DeltaRecord = prep_delta(session, default_delving_user, add_row_a_b4, add_row_a_b5)
    delta.status_log = [['processing', '2022-11-17T20:16:48.000000+00:00', 'posts ready'],
                        ['complete', '2022-11-17T20:16:50.000000+00:00', 'computation time:2.0...9640808105'],
                        ['processing', '2022-11-17T20:19:38.000000+00:00', 'Obsolete - old version:22'],
                        ['complete', '2022-11-17T20:19:41.000000+00:00', None],
                        ['processing', '2022-11-17T21:08:12.000000+00:00', 'Wierd Status:process...version:-1']]
    assert len(delta.status_log) == 5
    delta.engine_version = ENGINE_VERSION - 1
    delta.status = DELTA_STATUS.COMPLETE.value
    delta.calculate()
    assert len(delta.status_log) == 6
    assert [log.value is not None for log in delta.status_log]


def test_delta_only_recomputes_when_stuck(session, default_delving_user, add_row_a_b4, add_row_a_b5):
    delta: DeltaRecord = prep_delta(session, default_delving_user, add_row_a_b4, add_row_a_b5)

    old_skip = environ.get("SKIP_CALCS", False)
    del environ["SKIP_CALCS"]

    delta.maybe_attempt_computation()
    assert delta.status == DELTA_STATUS.COMPLETE.value
    assert len(delta.status_log) == 2

    delta.engine_version = ENGINE_VERSION - 1
    delta.status = DELTA_STATUS.PROCESSING.value
    delta.maybe_attempt_computation()
    assert len(delta.status_log) == 2
    assert delta.status == DELTA_STATUS.PROCESSING.value

    delta.engine_version = ENGINE_VERSION - 1
    delta.status = DELTA_STATUS.QUEUED.value
    delta.maybe_attempt_computation()
    assert len(delta.status_log) == 2
    assert delta.status == DELTA_STATUS.QUEUED.value

    delta.date_modified = ten_minutes_ago_str()
    delta.maybe_attempt_computation()
    assert len(delta.status_log) == 4
    assert delta.status == DELTA_STATUS.COMPLETE.value

    if old_skip:
        environ["SKIP_CALCS"] = old_skip


def test_process_change_report_save_to_bucket(session, fake_delving_user, single_cell_a, single_cell_b1):

    delta = prep_delta(session, fake_delving_user, single_cell_a, single_cell_b1)
    delta.calculate()

    delta.generate_and_store_change_report()

    with delta._fetch_file_from_storage(delta.change_report_blob_name()) as local_path:
        delvewb = DelveWorkbook(local_path)
        assert delvewb is not None

# Testing whether lsh similarity value is close to to jaccard similarity value from minhash file


def test_formula_jaccard_similarity(session, fake_delving_user, formula_similarity_v1, formula_similarity_v2):
    delta = prep_delta(session, fake_delving_user, formula_similarity_v1, formula_similarity_v2)
    delta.calculate()

    fresh_delta = DeltaRecord.get_by(session, delta_id=delta.delta_id)
    fresh_delta.load_changesets()

    sheet1_changeset = fresh_delta.changesets[0]
    put_breakpoint_here = 'put_breakpoint_here'
