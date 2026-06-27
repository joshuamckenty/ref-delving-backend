from http import HTTPStatus
from os import environ

import pytest

from api.models.delta_record import DELTA_STATUS
from api.models.folio import Folio
from api.models.post import FileStatus, Post
from api.models.scan import ScanStatus, WorkbookScanResult
from api.test.helpers import make_test_folio
from api.utils import hash_file_at_path
from engine.delvewb import DelveWorkbook
from engine.wb_scanner import SCANNER_VERSION


def test_fetch_post(default_user_session, basic_folio: Folio):
    post = basic_folio.posts[0]
    fetched_resp = default_user_session["client"].get(f'/folio/{basic_folio.folio_id}/post/{post.post_id}')
    assert fetched_resp.status_code == 200
    fetched_post = fetched_resp.json()
    initial_post = post.dict(by_alias=True)
    for key, val in initial_post.items():
        if key not in ['owner_picture']:  # Doesn't exist until after the user tries logging in
            assert val == fetched_post[key]


@pytest.mark.skip("BITROTTED")
def test_file_retrieve_endpoint_returns_404(
    unauthorized_user_client, basic_folio
):
    left_post_id = basic_folio.post_objs[0].post_id
    resp = unauthorized_user_client.get(
        f"/post/{left_post_id}/retrieve.xlsx", allow_redirects=False
    )
    assert resp.status_code == 404

    resp = unauthorized_user_client.get(
        f"/post/{left_post_id}/retrieve.xlsx", params={'sharing_slug': basic_folio.sharing_slug}
    )

    assert resp.status_code == 200


@pytest.mark.skip("Bitrotted")
def test_get_file_from_post(default_user_session, basic_folio):
    left_post_id = basic_folio.post_objs[0].post_id
    resp = default_user_session["client"].get(
        f"/post/{left_post_id}/retrieve.xlsx", allow_redirects=False
    )
    assert resp.status_code == 307
    assert "https://storage.googleapis.com/" in resp.headers["location"]

    url_resp = default_user_session["client"].get(f"/post/{left_post_id}/redirect.xlsx")
    assert url_resp.status_code == 200
    assert "https://storage.googleapis.com/" in url_resp.json()["url"]


def test_upload_posts_and_get_delta(
    session, default_user_session, default_delving_user, single_cell_a, single_cell_b1
):
    folio = make_test_folio(
        session, default_user_session["client"], single_cell_a.filename, single_cell_a.sheet_path
    )
    left_post_id = folio.post_objs[0].post_id
    resp = default_user_session["client"].put(
        f"/folio/{folio.slug}",
        files={
            "files": (
                single_cell_b1.filename,
                open(single_cell_b1.sheet_path, "rb"),
                "application/octet-stream",
            )
        },
    )

    right_post_id = resp.json()["post"]["post_id"]
    queued_delta_resp = default_user_session["client"].get(
        f"/{default_delving_user.username}/{folio.slug}/delta/{left_post_id}/{right_post_id}"
    )
    assert queued_delta_resp.json()["status"] == DELTA_STATUS.NEW.value
    default_user_session["client"].get(
        f"/task/delta?delta_id={queued_delta_resp.json()['delta_id']}"
    )
    delta_resp = default_user_session["client"].get(
        f"/{default_delving_user.username}/{folio.slug}/delta/{left_post_id}/{right_post_id}"
    )
    delta = delta_resp.json()
    assert delta["status"] == "complete"

    assert len(delta["summaries"]) > 0


def test_process_post_task_by_hash(session, default_user_session, default_delving_user, single_cell_a):
    """
    doesn't test the task queuing. just tests the direct code path.
    we may get duplicate files with the same hash.
    """
    post1 = None
    with open(single_cell_a.sheet_path, "rb") as file_object:
        post1 = Post.create_post_from_file(session, file_object,
                                           single_cell_a.filename,
                                           default_delving_user)
        post1.file_status = FileStatus.UPLOAD_PENDING.value
        post1.processed_hash = None
        post1.processed_blob_name = None
        post1.save()
    assert post1.raw_hash == hash_file_at_path(single_cell_a.sheet_path)

    post2 = None
    with open(single_cell_a.sheet_path, "rb") as file_object:
        post2 = Post.create_post_from_file(session, file_object,
                                           single_cell_a.filename,
                                           default_delving_user)
        post2.file_status = FileStatus.UPLOAD_PENDING.value
        post2.processed_hash = None
        post2.processed_blob_name = None
        post2.save()

    assert post1.hash == post2.hash

    task_response = default_user_session["client"].get(
        f"/task/process-post/hash/{post1.hash}"
    )
    assert task_response.status_code == 200
    fresh_post = Post.get_by(session, post_id=post1.post_id)
    assert fresh_post.file_status == FileStatus.PROCESSING_COMPLETE.value
    assert fresh_post.processed_hash is not None
    processed_blob_name = fresh_post.processed_blob_name
    assert processed_blob_name is not None
    with fresh_post._fetch_file_from_storage(processed_blob_name) as (processed_wb_local_path, _, _):
        workbook = DelveWorkbook(processed_wb_local_path)
        post_id = workbook.get_post_id_metadata()
        assert post_id is not None
        assert hash_file_at_path(processed_wb_local_path) == fresh_post.processed_hash

    post2.load()
    assert post2.file_status == FileStatus.PROCESSING_COMPLETE.value


def test_downloading_unproccesed_posts_returns_http_conflict(
        session,
        default_user_session,
        basic_folio: Folio,
        default_delving_user):

    post = Post.create_pending_post(session, default_delving_user, 'foo.xlsx', '7')
    basic_folio.claim_post(post)
    response = default_user_session["client"].get(f'/folio/{basic_folio.folio_id}/post/{post.post_id}/redirect.xlsx?subtype=processed')
    assert response.status_code == HTTPStatus.CONFLICT


@pytest.mark.google
def test_policy_url_by_subtype(real_google_storage, non_dev_env, basic_folio, session, default_user_session, default_delving_user):
    if not environ.get('GOOGLE_APPLICATION_CREDENTIALS'):
        pytest.skip("Can't test signed uploads without full google credentials set")
    post = basic_folio.posts[0]
    test_hashes = [('original', post.raw_blob_name), ('processed', post.processed_blob_name)]
    for (subtype, expected_hash) in test_hashes:
        response = default_user_session["client"].get(f'/folio/{basic_folio.folio_id}/post/{post.post_id}/redirect.xlsx?subtype={subtype}')
        json = response.json()
        assert expected_hash in json['url']


def test_process_post_task(session, default_user_session, default_delving_user, single_cell_a):
    # PRAGMA: this looks like a duplicate of test_process_post_task_by_hash —B
    # TODO: investigate and remove one of these tests
    post = None
    with open(single_cell_a.sheet_path, "rb") as file_object:
        post = Post.create_post_from_file(session, file_object,
                                          single_cell_a.filename,
                                          default_delving_user)

    task_response = default_user_session["client"].get("/task/process-post", params={"post_id": post.post_id})

    assert task_response.status_code == 200
    fresh_post = Post.get_by(session, post_id=post.post_id)
    assert fresh_post.file_status == FileStatus.PROCESSING_COMPLETE.value
    assert fresh_post.processed_hash is not None
    processed_blob_name = fresh_post.processed_blob_name
    assert processed_blob_name is not None
    with fresh_post._fetch_file_from_storage(processed_blob_name) as (processed_wb_local_path, _, _):
        workbook = DelveWorkbook(processed_wb_local_path)
        post_id = workbook.get_post_id_metadata()
        assert post_id is not None
        assert hash_file_at_path(processed_wb_local_path) == fresh_post.processed_hash


def test_scan_post_task_by_hash(session, default_user_session, default_delving_user, single_cell_a):
    post1 = None
    with open(single_cell_a.sheet_path, "rb") as file_object:
        post1 = Post.create_post_from_file(session, file_object,
                                           single_cell_a.filename,
                                           default_delving_user)
        post1.file_status = FileStatus.UPLOAD_PENDING.value
        post1.processed_hash = None
        post1.processed_blob_name = None
        post1.save()
    assert post1.raw_hash == hash_file_at_path(single_cell_a.sheet_path)

    existing_scan = WorkbookScanResult.get_by_file_hash(session, post1.raw_hash)
    existing_scan.status = ScanStatus.NOT_READY.value
    existing_scan.scan = None
    existing_scan.scanner_version = -1
    existing_scan.save()

    task_response = default_user_session["client"].get(
        f"/task/scan/file-hash/{post1.hash}"
    )
    assert task_response.status_code == HTTPStatus.OK or task_response.status_code == HTTPStatus.ACCEPTED

    scan = WorkbookScanResult.get_by_file_hash(session, post1.hash)
    assert scan.status == ScanStatus.SUMMARY_COMPLETE.value
    assert scan.scanner_version == SCANNER_VERSION
